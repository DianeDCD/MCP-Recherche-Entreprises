from __future__ import annotations

import asyncio
import csv
import json
import math
import uuid
from contextvars import ContextVar
from email.utils import parsedate_to_datetime
from datetime import timezone
import os
import re
import time
from collections import Counter
from datetime import datetime
from pathlib import Path
from typing import Any

import httpx
import uvicorn
from dotenv import load_dotenv
from mcp.server.mcpserver import MCPServer
from starlette.requests import Request
from starlette.responses import FileResponse, JSONResponse

load_dotenv()

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

API_BASE_URL = os.getenv(
    "API_BASE_URL",
    "https://recherche-entreprises.api.gouv.fr",
).rstrip("/")

HOST = os.getenv("MCP_HOST", "0.0.0.0")
PORT = int(os.getenv("MCP_PORT", "8011"))

# Exemple :
# PUBLIC_BASE_URL=https://entreprises.exemple.fr
PUBLIC_BASE_URL = os.getenv("PUBLIC_BASE_URL", "").rstrip("/")

USER_AGENT = os.getenv(
    "USER_AGENT",
    "mcp-recherche-entreprises/1.0 (+MCP; prospection)",
)

EXPORT_DIR = Path(
    os.getenv(
        "EXPORT_DIR",
        str(Path(__file__).parent / "exports"),
    )
)
EXPORT_DIR.mkdir(parents=True, exist_ok=True)

MAX_EXPORT_RESULTS = int(os.getenv("MAX_EXPORT_RESULTS", "5000"))
MAX_ANALYSIS_RESULTS = int(os.getenv("MAX_ANALYSIS_RESULTS", "1000"))
REQUEST_TIMEOUT = float(os.getenv("REQUEST_TIMEOUT", "30"))

# L'API Recherche d'entreprises limite le débit.
# 0.16 s ≈ 6,25 appels/s, donc marge sous 7 appels/s.
MIN_REQUEST_INTERVAL = float(os.getenv("MIN_REQUEST_INTERVAL", "0.16"))


# ---------------------------------------------------------------------------
# Serveur MCP
# ---------------------------------------------------------------------------

server = MCPServer(
    "Recherche d'entreprises",
    description=(
        "Recherche, qualification et prospection d'entreprises françaises "
        "à partir de l'API Recherche d'entreprises. "
        "Pour les contrôles Sirene fins, l'historique ou les recherches exactes "
        "à la maille établissement, utiliser le MCP Sirene."
    ),
    version="1.2.0",
)


# ---------------------------------------------------------------------------
# Utilitaires HTTP / API
# ---------------------------------------------------------------------------

_last_request_at = 0.0
_request_lock = asyncio.Lock()
_cooldown_until = 0.0
EXPORT_TTL_SECONDS = max(60, int(os.getenv("EXPORT_TTL_SECONDS", "900")))
MAX_API_ATTEMPTS = max(1, int(os.getenv("MAX_API_ATTEMPTS", "5")))
MAX_RETRY_WAIT = max(1.0, float(os.getenv("MAX_RETRY_WAIT", "60")))
_stats: ContextVar[dict[str, Any] | None] = ContextVar("request_stats", default=None)


class APIError(RuntimeError):
    pass


def _retry_delay(value: str | None, attempt: int) -> float:
    """Retry-After accepte un nombre de secondes ou une date HTTP."""
    try:
        delay = float(value) if value else float("nan")
        if math.isfinite(delay) and delay >= 0:
            return delay
    except ValueError:
        pass
    if value:
        try:
            date = parsedate_to_datetime(value)
            if date.tzinfo is None:
                date = date.replace(tzinfo=timezone.utc)
            return max(0.0, date.timestamp() - time.time())
        except (ValueError, TypeError, OverflowError):
            pass
    return min(2 ** attempt, MAX_RETRY_WAIT)



def _clean_identifier(value: str) -> str:
    """Conserve uniquement les chiffres d'un SIREN/SIRET."""
    return re.sub(r"\D", "", value or "")


def _compact_params(**kwargs: Any) -> dict[str, Any]:
    """
    Retire les paramètres vides et convertit :
    - bool -> true/false
    - listes -> valeurs séparées par des virgules
    """
    params: dict[str, Any] = {}

    for key, value in kwargs.items():
        if value is None or value == "":
            continue

        if isinstance(value, bool):
            params[key] = str(value).lower()

        elif isinstance(value, (list, tuple, set)):
            if value:
                params[key] = ",".join(str(v) for v in value)

        else:
            params[key] = value

    return params


async def _rate_limit() -> None:
    """Espace les appels sortants vers l'API."""
    global _last_request_at

    async with _request_lock:
        wait = max(_last_request_at + MIN_REQUEST_INTERVAL, _cooldown_until) - time.monotonic()
        if wait > MAX_RETRY_WAIT:
            raise APIError("API temporairement limitée : délai de reprise supérieur à la limite d'attente.")
        if wait > 0:
            await asyncio.sleep(wait)
        _last_request_at = time.monotonic()


async def _api_get(path: str, params: dict[str, Any]) -> dict[str, Any]:
    global _cooldown_until
    stats = _stats.get()
    async with httpx.AsyncClient(timeout=REQUEST_TIMEOUT, headers={
        "Accept": "application/json", "User-Agent": USER_AGENT,
    }) as client:
        for attempt in range(MAX_API_ATTEMPTS):
            await _rate_limit()
            if stats is not None:
                stats["appels_api"] += 1
            try:
                response = await client.get(f"{API_BASE_URL}{path}", params=params)
            except httpx.RequestError as exc:
                raise APIError(f"Erreur réseau API : {type(exc).__name__}") from exc
            if response.status_code == 429:
                if stats is not None:
                    stats["reponses_429"] += 1
                delay = _retry_delay(response.headers.get("Retry-After"), attempt)
                _cooldown_until = max(_cooldown_until, time.monotonic() + delay)
                if attempt + 1 == MAX_API_ATTEMPTS:
                    raise APIError("HTTP 429 : nombre maximal de tentatives atteint.")
                if delay > MAX_RETRY_WAIT:
                    raise APIError(f"HTTP 429 : reprise demandée dans {delay:.0f} s ; relancer plus tard.")
                if stats is not None:
                    stats["nouvelles_tentatives_429"] += 1
                continue
            if response.status_code >= 400:
                raise APIError(f"API Recherche d'entreprises : HTTP {response.status_code}.")
            try:
                data = response.json()
                if not isinstance(data, dict) or not isinstance(data.get("results"), list):
                    raise ValueError("Réponse API inattendue")
                return data
            except ValueError as exc:
                raise APIError("Réponse JSON API invalide ou inattendue.") from exc
    raise APIError("Appel API interrompu.")


# ---------------------------------------------------------------------------
# Normalisation des résultats
# ---------------------------------------------------------------------------

def _normalise_result(item: dict[str, Any]) -> dict[str, Any]:
    """Réduit une fiche API aux champs utiles pour le MCP."""
    return {
        "siren": item.get("siren"),
        "nom_complet": item.get("nom_complet"),
        "nom_raison_sociale": item.get("nom_raison_sociale"),
        "sigle": item.get("sigle"),
        "activite_principale": item.get("activite_principale"),
        "nature_juridique": item.get("nature_juridique"),
        "tranche_effectif_salarie": item.get("tranche_effectif_salarie"),
        "categorie_entreprise": item.get("categorie_entreprise"),
        "date_creation": item.get("date_creation"),
        "date_mise_a_jour": item.get("date_mise_a_jour"),
        "caractere_employeur": item.get("caractere_employeur"),
        "siege": item.get("siege") or {},
        "dirigeants": item.get("dirigeants") or [],
        "finances": item.get("finances") or {},
        "complements": item.get("complements") or {},
        "matching_etablissements": item.get("matching_etablissements") or [],
        "tva": item.get("tva"),
        "score": item.get("score"),
    }


def _semantic_warning(params: dict[str, Any]) -> list[str]:
    """Ajoute les avertissements métier utiles à l'interprétation."""
    warnings: list[str] = []

    q = str(params.get("q") or "").strip()
    digits = re.sub(r"\D", "", q)
    if q and digits == q and len(digits) in (9, 14):
        ignored = [
            key for key, value in params.items()
            if key not in {"q", "minimal", "include", "page", "per_page",
                           "page_etablissements", "limite_matching_etablissements"}
            and value not in (None, "", [], False)
        ]
        if ignored:
            warnings.append(
                "Attention : lorsqu'un SIREN (9 chiffres) ou un SIRET (14 chiffres) "
                "est fourni dans q, l'API effectue une recherche directe et ignore "
                "silencieusement les autres filtres métier."
            )

    if params.get("activite_principale") and any(
        params.get(key)
        for key in ("code_commune", "code_postal", "departement", "region", "epci")
    ):
        warnings.append(
            "Attention : activite_principale filtre l'activité de l'unité légale. "
            "Les filtres géographiques peuvent correspondre à ses établissements. "
            "Cela ne garantit pas que chaque établissement trouvé exerce lui-même "
            "cette activité. Pour une recherche exacte à la maille établissement, "
            "utiliser le MCP Sirene."
        )

    return warnings


def _build_search_params(
    q: str | None = None,
    activite_principale: list[str] | None = None,
    section_activite_principale: list[str] | None = None,
    categorie_entreprise: list[str] | None = None,
    etat_administratif: str | None = None,
    nature_juridique: list[str] | None = None,
    code_collectivite_territoriale: str | None = None,
    code_commune: list[str] | None = None,
    code_postal: list[str] | None = None,
    departement: list[str] | None = None,
    region: list[str] | None = None,
    epci: list[str] | None = None,
    tranche_effectif_salarie: list[str] | None = None,
    nom_personne: str | None = None,
    prenoms_personne: str | None = None,
    type_personne: str | None = None,
    date_naissance_personne_min: str | None = None,
    date_naissance_personne_max: str | None = None,
    ca_min: int | None = None,
    ca_max: int | None = None,
    resultat_net_min: int | None = None,
    resultat_net_max: int | None = None,
    convention_collective_renseignee: bool | None = None,
    egapro_renseignee: bool | None = None,
    est_achats_responsables: bool | None = None,
    est_alim_confiance: bool | None = None,
    est_association: bool | None = None,
    est_bio: bool | None = None,
    est_collectivite_territoriale: bool | None = None,
    est_entrepreneur_individuel: bool | None = None,
    est_entrepreneur_spectacle: bool | None = None,
    est_ess: bool | None = None,
    est_finess: bool | None = None,
    est_organisme_formation: bool | None = None,
    est_patrimoine_vivant: bool | None = None,
    est_qualiopi: bool | None = None,
    est_rge: bool | None = None,
    est_siae: bool | None = None,
    est_administration: bool | None = None,
    est_societe_mission: bool | None = None,
    est_uai: bool | None = None,
    id_convention_collective: str | None = None,
    id_finess: str | None = None,
    id_rge: str | None = None,
    id_uai: str | None = None,
    sort_by_size: bool | None = None,
    minimal: bool | None = None,
    include: list[str] | None = None,
    limite_matching_etablissements: int | None = None,
    page_etablissements: int | None = None,
) -> dict[str, Any]:
    return _compact_params(
        q=q, activite_principale=activite_principale,
        section_activite_principale=section_activite_principale,
        categorie_entreprise=categorie_entreprise, etat_administratif=etat_administratif,
        nature_juridique=nature_juridique,
        code_collectivite_territoriale=code_collectivite_territoriale,
        code_commune=code_commune, code_postal=code_postal, departement=departement,
        region=region, epci=epci, tranche_effectif_salarie=tranche_effectif_salarie,
        nom_personne=nom_personne, prenoms_personne=prenoms_personne,
        type_personne=type_personne,
        date_naissance_personne_min=date_naissance_personne_min,
        date_naissance_personne_max=date_naissance_personne_max,
        ca_min=ca_min, ca_max=ca_max, resultat_net_min=resultat_net_min,
        resultat_net_max=resultat_net_max,
        convention_collective_renseignee=convention_collective_renseignee,
        egapro_renseignee=egapro_renseignee,
        est_achats_responsables=est_achats_responsables,
        est_alim_confiance=est_alim_confiance, est_association=est_association,
        est_bio=est_bio, est_collectivite_territoriale=est_collectivite_territoriale,
        est_entrepreneur_individuel=est_entrepreneur_individuel,
        est_entrepreneur_spectacle=est_entrepreneur_spectacle, est_ess=est_ess,
        est_finess=est_finess, est_organisme_formation=est_organisme_formation,
        est_patrimoine_vivant=est_patrimoine_vivant, est_qualiopi=est_qualiopi,
        est_rge=est_rge, est_siae=est_siae, est_administration=est_administration,
        est_societe_mission=est_societe_mission, est_uai=est_uai,
        id_convention_collective=id_convention_collective, id_finess=id_finess,
        id_rge=id_rge, id_uai=id_uai, sort_by_size=sort_by_size, minimal=minimal,
        include=include, limite_matching_etablissements=limite_matching_etablissements,
        page_etablissements=page_etablissements,
    )


async def _search_page(
    params: dict[str, Any],
    page: int,
    per_page: int,
) -> dict[str, Any]:
    """Récupère une page de résultats."""
    query = dict(params)

    query["page"] = max(page, 1)
    query["per_page"] = min(max(per_page, 1), 25)

    return await _api_get("/search", query)


async def _collect(
    params: dict[str, Any],
    max_results: int,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Collecte bornée ; conserve les pages reçues si un appel échoue."""
    max_results = max(1, max_results)
    started = time.monotonic()
    stats = {"appels_api": 0, "reponses_429": 0, "nouvelles_tentatives_429": 0}
    token = _stats.set(stats)
    collected: list[dict[str, Any]] = []
    total_results = None
    page = 1
    pages = 0
    errors: list[str] = []
    reason = "limite_atteinte"
    complete = False
    try:
        while len(collected) < max_results:
            try:
                data = await _search_page(params, page, 25)
            except APIError as exc:
                errors.append(str(exc))
                reason = "erreur_api"
                break
            pages += 1
            results = data.get("results") or []
            total_results = data.get("total_results", total_results)
            truncated = len(results) > max_results - len(collected)
            collected.extend(results[:max_results - len(collected)])
            if total_results is not None and len(collected) >= total_results:
                complete, reason = True, "fin_resultats"
                break
            if len(results) < 25:
                complete = not truncated and (total_results is None or len(collected) >= total_results)
                reason = "fin_resultats" if complete else "resultats_incomplets"
                break
            if data.get("total_pages") and page >= data["total_pages"]:
                reason = "fin_pagination_api"
                break
            if len(collected) >= max_results:
                break
            page += 1
    finally:
        _stats.reset(token)
    meta = {
        "total_results_api": total_results,
        "resultats_recuperes": len(collected),
        "limite_appliquee": max_results,
        "pages_parcourues": pages,
        "extraction_complete": complete,
        "statut": "complet" if complete else ("echec" if errors and not collected else "partiel"),
        "motif_arret": reason,
        "page_arret": page,
        "erreurs": errors,
        "duree_secondes": round(time.monotonic() - started, 3),
        "filtres_appliques": dict(params),
        **stats,
    }
    return collected, meta


# ---------------------------------------------------------------------------
# Outils MCP
# ---------------------------------------------------------------------------

@server.tool()
def capacites() -> dict[str, Any]:
    """Explique le périmètre du MCP et ses limites métier."""
    return {
        "objectif": "Recherche, qualification et prospection d'entreprises françaises.",
        "source": "API Recherche d'entreprises",
        "version_mcp": "1.2.0",
        "points_forts": [
            "Recherche par nom, adresse, SIREN ou SIRET",
            "Filtres géographiques : commune, code postal, département, région, EPCI",
            "Activité principale et section d'activité de l'unité légale",
            "État administratif, catégorie d'entreprise et nature juridique",
            "Tranches d'effectifs",
            "Recherche de dirigeants ou élus, avec filtre de naissance",
            "Filtres financiers lorsque les données sont disponibles",
            "Filtres spécialisés : association, ESS, RGE, Qualiopi, Bio, FINESS, UAI, SIAE, formation, EPV, RFAR, etc.",
            "Recherche autour d'un point géographique",
            "Prospection multi-pages",
            "Analyse synthétique d'une population",
            "Exports CSV, XLSX, ODS et Parquet avec sélection ordonnée des colonnes",
        ],
        "limites_metier": [
            "Pas de recherche historique Sirene ni d'état à une date donnée.",
            "activite_principale porte sur l'unité légale et non sur l'activité propre de chaque établissement.",
            "Pour les contrôles précis à la maille établissement/SIRET, utiliser le MCP Sirene.",
            "Les unités non diffusibles ne sont pas accessibles par cette API.",
            "Une recherche q contenant exactement un SIREN ou un SIRET ignore les autres filtres métier.",
        ],
    }


@server.tool()
async def rechercher_identifiant(
    identifiant: str,
    inclure_dirigeants: bool = True,
    inclure_finances: bool = True,
    inclure_etablissements: bool = True,
    inclure_tva: bool = False,
) -> dict[str, Any]:
    """
    Recherche directement une entreprise par SIREN ou SIRET.

    Usage :
    - qualification d'une entreprise ;
    - contrôle rapide ;
    - récupération des dirigeants, finances et établissements disponibles.

    Pour comparer précisément avec les données Sirene, croiser ensuite
    le résultat avec le MCP Sirene.
    """
    identifiant = _clean_identifier(identifiant)

    if len(identifiant) not in (9, 14):
        raise ValueError(
            "L'identifiant doit contenir 9 chiffres (SIREN) "
            "ou 14 chiffres (SIRET)."
        )

    include = ["siege", "complements"]

    if inclure_dirigeants:
        include.append("dirigeants")

    if inclure_finances:
        include.append("finances")

    if inclure_etablissements:
        include.append("matching_etablissements")

    if inclure_tva:
        include.append("tva")

    params = _compact_params(
        q=identifiant,
        minimal=True,
        include=include,
        limite_matching_etablissements=(
            100 if inclure_etablissements else None
        ),
        per_page=1,
    )

    data = await _api_get("/search", params)
    results = data.get("results") or []

    return {
        "identifiant_recherche": identifiant,
        "trouve": bool(results),
        "total_results": data.get("total_results", len(results)),
        "resultat": (
            _normalise_result(results[0])
            if results
            else None
        ),
    }


@server.tool()
async def rechercher_entreprises(
    q: str | None = None,
    activite_principale: list[str] | None = None,
    section_activite_principale: list[str] | None = None,
    categorie_entreprise: list[str] | None = None,
    etat_administratif: str | None = None,
    nature_juridique: list[str] | None = None,
    code_collectivite_territoriale: str | None = None,
    code_commune: list[str] | None = None,
    code_postal: list[str] | None = None,
    departement: list[str] | None = None,
    region: list[str] | None = None,
    epci: list[str] | None = None,
    tranche_effectif_salarie: list[str] | None = None,
    nom_personne: str | None = None,
    prenoms_personne: str | None = None,
    type_personne: str | None = None,
    date_naissance_personne_min: str | None = None,
    date_naissance_personne_max: str | None = None,
    ca_min: int | None = None,
    ca_max: int | None = None,
    resultat_net_min: int | None = None,
    resultat_net_max: int | None = None,
    convention_collective_renseignee: bool | None = None,
    egapro_renseignee: bool | None = None,
    est_achats_responsables: bool | None = None,
    est_alim_confiance: bool | None = None,
    est_association: bool | None = None,
    est_bio: bool | None = None,
    est_collectivite_territoriale: bool | None = None,
    est_entrepreneur_individuel: bool | None = None,
    est_entrepreneur_spectacle: bool | None = None,
    est_ess: bool | None = None,
    est_finess: bool | None = None,
    est_organisme_formation: bool | None = None,
    est_patrimoine_vivant: bool | None = None,
    est_qualiopi: bool | None = None,
    est_rge: bool | None = None,
    est_siae: bool | None = None,
    est_administration: bool | None = None,
    est_societe_mission: bool | None = None,
    est_uai: bool | None = None,
    id_convention_collective: str | None = None,
    id_finess: str | None = None,
    id_rge: str | None = None,
    id_uai: str | None = None,
    sort_by_size: bool | None = None,
    page: int = 1,
    per_page: int = 10,
    limite_matching_etablissements: int = 20,
    page_etablissements: int = 1,
    inclure_dirigeants: bool = True,
    inclure_finances: bool = True,
    inclure_etablissements: bool = True,
    inclure_tva: bool = False,
    inclure_score: bool = False,
) -> dict[str, Any]:
    """Recherche multicritère complète sur l'API Recherche d'entreprises."""
    include = ["siege", "complements"]
    if inclure_dirigeants: include.append("dirigeants")
    if inclure_finances: include.append("finances")
    if inclure_etablissements: include.append("matching_etablissements")
    if inclure_tva: include.append("tva")
    if inclure_score: include.append("score")

    params = _build_search_params(
        q=q, activite_principale=activite_principale,
        section_activite_principale=section_activite_principale,
        categorie_entreprise=categorie_entreprise, etat_administratif=etat_administratif,
        nature_juridique=nature_juridique,
        code_collectivite_territoriale=code_collectivite_territoriale,
        code_commune=code_commune, code_postal=code_postal, departement=departement,
        region=region, epci=epci, tranche_effectif_salarie=tranche_effectif_salarie,
        nom_personne=nom_personne, prenoms_personne=prenoms_personne,
        type_personne=type_personne,
        date_naissance_personne_min=date_naissance_personne_min,
        date_naissance_personne_max=date_naissance_personne_max,
        ca_min=ca_min, ca_max=ca_max, resultat_net_min=resultat_net_min,
        resultat_net_max=resultat_net_max,
        convention_collective_renseignee=convention_collective_renseignee,
        egapro_renseignee=egapro_renseignee,
        est_achats_responsables=est_achats_responsables, est_alim_confiance=est_alim_confiance,
        est_association=est_association, est_bio=est_bio,
        est_collectivite_territoriale=est_collectivite_territoriale,
        est_entrepreneur_individuel=est_entrepreneur_individuel,
        est_entrepreneur_spectacle=est_entrepreneur_spectacle, est_ess=est_ess,
        est_finess=est_finess, est_organisme_formation=est_organisme_formation,
        est_patrimoine_vivant=est_patrimoine_vivant, est_qualiopi=est_qualiopi,
        est_rge=est_rge, est_siae=est_siae, est_administration=est_administration,
        est_societe_mission=est_societe_mission, est_uai=est_uai,
        id_convention_collective=id_convention_collective, id_finess=id_finess,
        id_rge=id_rge, id_uai=id_uai,
        sort_by_size=sort_by_size, minimal=True, include=include,
        limite_matching_etablissements=(min(max(limite_matching_etablissements, 1), 100) if inclure_etablissements else None),
        page_etablissements=max(page_etablissements, 1),
    )
    data = await _search_page(params, page=max(page, 1), per_page=per_page)
    return {
        "total_results": data.get("total_results"),
        "page": max(page, 1),
        "per_page": min(max(per_page, 1), 25),
        "page_etablissements": max(page_etablissements, 1),
        "avertissements": _semantic_warning(params),
        "resultats": [_normalise_result(item) for item in (data.get("results") or [])],
    }

@server.tool()
async def rechercher_autour(
    latitude: float,
    longitude: float,
    rayon_km: float = 5,
    activite_principale: list[str] | None = None,
    section_activite_principale: list[str] | None = None,
    page: int = 1,
    per_page: int = 10,
    limite_matching_etablissements: int = 20,
    page_etablissements: int = 1,
    sort_by_size: bool | None = None,
    inclure_dirigeants: bool = True,
    inclure_finances: bool = True,
    inclure_etablissements: bool = True,
) -> dict[str, Any]:
    """Recherche des entreprises autour de coordonnées géographiques (rayon <= 50 km)."""
    if rayon_km <= 0 or rayon_km > 50:
        raise ValueError("Le rayon doit être supérieur à 0 et inférieur ou égal à 50 km.")
    if not (-90 <= latitude <= 90):
        raise ValueError("La latitude doit être comprise entre -90 et 90.")
    if not (-180 <= longitude <= 180):
        raise ValueError("La longitude doit être comprise entre -180 et 180.")

    include = ["siege", "complements"]
    if inclure_dirigeants: include.append("dirigeants")
    if inclure_finances: include.append("finances")
    if inclure_etablissements: include.append("matching_etablissements")

    params = _compact_params(
        lat=latitude, long=longitude, radius=rayon_km,
        activite_principale=activite_principale,
        section_activite_principale=section_activite_principale,
        minimal=True, include=include,
        limite_matching_etablissements=(min(max(limite_matching_etablissements, 1), 100) if inclure_etablissements else None),
        page=max(page, 1), per_page=min(max(per_page, 1), 25),
        page_etablissements=max(page_etablissements, 1), sort_by_size=sort_by_size,
    )
    data = await _api_get("/near_point", params)
    return {
        "total_results": data.get("total_results"), "page": max(page, 1),
        "page_etablissements": max(page_etablissements, 1), "rayon_km": rayon_km,
        "resultats": [_normalise_result(item) for item in (data.get("results") or [])],
    }

@server.tool()
async def prospecter(
    q: str | None = None,
    activite_principale: list[str] | None = None,
    section_activite_principale: list[str] | None = None,
    categorie_entreprise: list[str] | None = None,
    etat_administratif: str | None = None,
    nature_juridique: list[str] | None = None,
    code_collectivite_territoriale: str | None = None,
    code_commune: list[str] | None = None,
    code_postal: list[str] | None = None,
    departement: list[str] | None = None,
    region: list[str] | None = None,
    epci: list[str] | None = None,
    tranche_effectif_salarie: list[str] | None = None,
    nom_personne: str | None = None,
    prenoms_personne: str | None = None,
    type_personne: str | None = None,
    date_naissance_personne_min: str | None = None,
    date_naissance_personne_max: str | None = None,
    ca_min: int | None = None,
    ca_max: int | None = None,
    resultat_net_min: int | None = None,
    resultat_net_max: int | None = None,
    convention_collective_renseignee: bool | None = None,
    egapro_renseignee: bool | None = None,
    est_achats_responsables: bool | None = None,
    est_alim_confiance: bool | None = None,
    est_association: bool | None = None,
    est_bio: bool | None = None,
    est_collectivite_territoriale: bool | None = None,
    est_entrepreneur_individuel: bool | None = None,
    est_entrepreneur_spectacle: bool | None = None,
    est_ess: bool | None = None,
    est_finess: bool | None = None,
    est_organisme_formation: bool | None = None,
    est_patrimoine_vivant: bool | None = None,
    est_qualiopi: bool | None = None,
    est_rge: bool | None = None,
    est_siae: bool | None = None,
    est_administration: bool | None = None,
    est_societe_mission: bool | None = None,
    est_uai: bool | None = None,
    id_convention_collective: str | None = None,
    id_finess: str | None = None,
    id_rge: str | None = None,
    id_uai: str | None = None,
    sort_by_size: bool = True,
    nombre_max: int = 100,
) -> dict[str, Any]:
    """Constitue une liste de prospects multi-pages (500 fiches max renvoyées au modèle)."""
    nombre_max = min(max(nombre_max, 1), 500)
    params = _build_search_params(
        q=q, activite_principale=activite_principale,
        section_activite_principale=section_activite_principale,
        categorie_entreprise=categorie_entreprise, etat_administratif=etat_administratif,
        nature_juridique=nature_juridique,
        code_collectivite_territoriale=code_collectivite_territoriale,
        code_commune=code_commune, code_postal=code_postal, departement=departement,
        region=region, epci=epci, tranche_effectif_salarie=tranche_effectif_salarie,
        nom_personne=nom_personne, prenoms_personne=prenoms_personne,
        type_personne=type_personne,
        date_naissance_personne_min=date_naissance_personne_min,
        date_naissance_personne_max=date_naissance_personne_max,
        ca_min=ca_min, ca_max=ca_max, resultat_net_min=resultat_net_min,
        resultat_net_max=resultat_net_max,
        convention_collective_renseignee=convention_collective_renseignee,
        egapro_renseignee=egapro_renseignee,
        est_achats_responsables=est_achats_responsables, est_alim_confiance=est_alim_confiance,
        est_association=est_association, est_bio=est_bio,
        est_collectivite_territoriale=est_collectivite_territoriale,
        est_entrepreneur_individuel=est_entrepreneur_individuel,
        est_entrepreneur_spectacle=est_entrepreneur_spectacle, est_ess=est_ess,
        est_finess=est_finess, est_organisme_formation=est_organisme_formation,
        est_patrimoine_vivant=est_patrimoine_vivant, est_qualiopi=est_qualiopi,
        est_rge=est_rge, est_siae=est_siae, est_administration=est_administration,
        est_societe_mission=est_societe_mission, est_uai=est_uai,
        id_convention_collective=id_convention_collective, id_finess=id_finess,
        id_rge=id_rge, id_uai=id_uai,
        sort_by_size=sort_by_size, minimal=True,
        include=["siege", "complements", "dirigeants", "finances"],
    )
    rows, meta = await _collect(params, nombre_max)
    return {**meta, "avertissements": _semantic_warning(params),
            "prospects": [_normalise_result(item) for item in rows]}

@server.tool()
async def analyser_prospection(
    q: str | None = None,
    activite_principale: list[str] | None = None,
    section_activite_principale: list[str] | None = None,
    categorie_entreprise: list[str] | None = None,
    etat_administratif: str | None = None,
    nature_juridique: list[str] | None = None,
    code_collectivite_territoriale: str | None = None,
    code_commune: list[str] | None = None,
    code_postal: list[str] | None = None,
    departement: list[str] | None = None,
    region: list[str] | None = None,
    epci: list[str] | None = None,
    tranche_effectif_salarie: list[str] | None = None,
    nom_personne: str | None = None,
    prenoms_personne: str | None = None,
    type_personne: str | None = None,
    date_naissance_personne_min: str | None = None,
    date_naissance_personne_max: str | None = None,
    ca_min: int | None = None,
    ca_max: int | None = None,
    resultat_net_min: int | None = None,
    resultat_net_max: int | None = None,
    convention_collective_renseignee: bool | None = None,
    egapro_renseignee: bool | None = None,
    est_achats_responsables: bool | None = None,
    est_alim_confiance: bool | None = None,
    est_association: bool | None = None,
    est_bio: bool | None = None,
    est_collectivite_territoriale: bool | None = None,
    est_entrepreneur_individuel: bool | None = None,
    est_entrepreneur_spectacle: bool | None = None,
    est_ess: bool | None = None,
    est_finess: bool | None = None,
    est_organisme_formation: bool | None = None,
    est_patrimoine_vivant: bool | None = None,
    est_qualiopi: bool | None = None,
    est_rge: bool | None = None,
    est_siae: bool | None = None,
    est_administration: bool | None = None,
    est_societe_mission: bool | None = None,
    est_uai: bool | None = None,
    id_convention_collective: str | None = None,
    id_finess: str | None = None,
    id_rge: str | None = None,
    id_uai: str | None = None,
    nombre_max_analyse: int = 500,
) -> dict[str, Any]:
    """Analyse une population sans renvoyer toutes les fiches au modèle."""
    nombre_max_analyse = min(max(nombre_max_analyse, 1), MAX_ANALYSIS_RESULTS)
    params = _build_search_params(
        q=q, activite_principale=activite_principale,
        section_activite_principale=section_activite_principale,
        categorie_entreprise=categorie_entreprise, etat_administratif=etat_administratif,
        nature_juridique=nature_juridique,
        code_collectivite_territoriale=code_collectivite_territoriale,
        code_commune=code_commune, code_postal=code_postal, departement=departement,
        region=region, epci=epci, tranche_effectif_salarie=tranche_effectif_salarie,
        nom_personne=nom_personne, prenoms_personne=prenoms_personne,
        type_personne=type_personne,
        date_naissance_personne_min=date_naissance_personne_min,
        date_naissance_personne_max=date_naissance_personne_max,
        ca_min=ca_min, ca_max=ca_max, resultat_net_min=resultat_net_min,
        resultat_net_max=resultat_net_max,
        convention_collective_renseignee=convention_collective_renseignee,
        egapro_renseignee=egapro_renseignee,
        est_achats_responsables=est_achats_responsables, est_alim_confiance=est_alim_confiance,
        est_association=est_association, est_bio=est_bio,
        est_collectivite_territoriale=est_collectivite_territoriale,
        est_entrepreneur_individuel=est_entrepreneur_individuel,
        est_entrepreneur_spectacle=est_entrepreneur_spectacle, est_ess=est_ess,
        est_finess=est_finess, est_organisme_formation=est_organisme_formation,
        est_patrimoine_vivant=est_patrimoine_vivant, est_qualiopi=est_qualiopi,
        est_rge=est_rge, est_siae=est_siae, est_administration=est_administration,
        est_societe_mission=est_societe_mission, est_uai=est_uai,
        id_convention_collective=id_convention_collective, id_finess=id_finess,
        id_rge=id_rge, id_uai=id_uai,
        minimal=True, include=["siege", "complements"],
    )
    rows, meta = await _collect(params, nombre_max_analyse)
    categories = Counter(item.get("categorie_entreprise") or "Non renseignée" for item in rows)
    activites = Counter(item.get("activite_principale") or "Non renseignée" for item in rows)
    effectifs = Counter(item.get("tranche_effectif_salarie") or "Non renseignée" for item in rows)
    natures = Counter(item.get("nature_juridique") or "Non renseignée" for item in rows)
    return {
        **meta, "avertissements": _semantic_warning(params),
        "repartition_categories_entreprise": categories.most_common(20),
        "principales_activites": activites.most_common(20),
        "repartition_tranches_effectif": effectifs.most_common(30),
        "principales_natures_juridiques": natures.most_common(20),
        "echantillon": [{"siren": i.get("siren"), "nom_complet": i.get("nom_complet"),
                         "activite_principale": i.get("activite_principale")} for i in rows[:10]],
    }

# ---------------------------------------------------------------------------
# Export CSV
# ---------------------------------------------------------------------------

def _csv_row(item: dict[str, Any]) -> dict[str, Any]:
    siege = item.get("siege") or {}
    dirigeants = item.get("dirigeants") or []
    finances = item.get("finances") or {}

    noms_dirigeants: list[str] = []

    for dirigeant in dirigeants[:10]:
        nom = " ".join(
            str(value)
            for value in (
                dirigeant.get("prenoms"),
                dirigeant.get("nom"),
                dirigeant.get("denomination"),
            )
            if value
        ).strip()

        if nom:
            noms_dirigeants.append(nom)

    return {
        "siren": item.get("siren"),
        "nom_complet": item.get("nom_complet"),
        "nom_raison_sociale": item.get("nom_raison_sociale"),
        "activite_principale": item.get("activite_principale"),
        "nature_juridique": item.get("nature_juridique"),
        "categorie_entreprise": item.get("categorie_entreprise"),
        "tranche_effectif_salarie": item.get("tranche_effectif_salarie"),
        "date_creation": item.get("date_creation"),
        "siret_siege": siege.get("siret"),
        "adresse_siege": siege.get("adresse"),
        "code_postal_siege": siege.get("code_postal"),
        "libelle_commune_siege": siege.get("libelle_commune") or siege.get("commune"),
        "code_commune_siege": siege.get("code_commune"),
        "dirigeants": " | ".join(noms_dirigeants),
        "finances": json.dumps(finances, ensure_ascii=False) if finances else "",
    }


def _cleanup_exports() -> None:
    for path in EXPORT_DIR.iterdir():
        if re.fullmatch(r".+_[0-9a-f]{32}\.(csv|xlsx|ods|parquet)", path.name):
            try:
                if path.is_file() and time.time() - path.stat().st_mtime >= EXPORT_TTL_SECONDS:
                    path.unlink(missing_ok=True)
            except FileNotFoundError:
                pass


def _validate_columns(colonnes: list[str] | None) -> list[str]:
    available = list(_csv_row({}))
    selected = available if colonnes is None else colonnes
    if not selected or len(selected) != len(set(selected)):
        raise ValueError("Choisir au moins une colonne, sans doublon.")
    unknown = [c for c in selected if c not in available]
    if unknown:
        raise ValueError(f"Colonnes inconnues : {unknown}. Colonnes disponibles : {available}")
    return list(selected)


@server.tool()
def colonnes_export_disponibles() -> dict[str, Any]:
    """Liste les colonnes sélectionnables, dans l'ordre d'export par défaut."""
    return {"colonnes": list(_csv_row({})), "formats": ["csv", "xlsx", "ods", "parquet"]}


def _write_export(target: Path, rows: list[dict[str, Any]], columns: list[str], fmt: str) -> None:
    import pandas as pd
    records = [{c: _csv_row(row).get(c) for c in columns} for row in rows]
    frame = pd.DataFrame(records, columns=columns).astype("string")
    try:
        if fmt == "parquet":
            frame.to_parquet(target, index=False, engine="pyarrow")
        else:
            # Empêche l'interprétation des champs textuels comme formules.
            for column in columns:
                frame[column] = frame[column].map(lambda v: "'" + v if isinstance(v, str) and v.startswith(("=", "+", "-", "@", "\t", "\r")) else v)
            if fmt == "csv":
                frame.to_csv(target, sep=";", index=False, encoding="utf-8-sig")
            else:
                frame.to_excel(target, index=False, engine="openpyxl" if fmt == "xlsx" else "odf")
    except Exception:
        target.unlink(missing_ok=True)
        raise


@server.tool()
async def exporter_prospection(
    q: str | None = None,
    activite_principale: list[str] | None = None,
    section_activite_principale: list[str] | None = None,
    categorie_entreprise: list[str] | None = None,
    etat_administratif: str | None = None,
    nature_juridique: list[str] | None = None,
    code_collectivite_territoriale: str | None = None,
    code_commune: list[str] | None = None,
    code_postal: list[str] | None = None,
    departement: list[str] | None = None,
    region: list[str] | None = None,
    epci: list[str] | None = None,
    tranche_effectif_salarie: list[str] | None = None,
    nom_personne: str | None = None,
    prenoms_personne: str | None = None,
    type_personne: str | None = None,
    date_naissance_personne_min: str | None = None,
    date_naissance_personne_max: str | None = None,
    ca_min: int | None = None,
    ca_max: int | None = None,
    resultat_net_min: int | None = None,
    resultat_net_max: int | None = None,
    convention_collective_renseignee: bool | None = None,
    egapro_renseignee: bool | None = None,
    est_achats_responsables: bool | None = None,
    est_alim_confiance: bool | None = None,
    est_association: bool | None = None,
    est_bio: bool | None = None,
    est_collectivite_territoriale: bool | None = None,
    est_entrepreneur_individuel: bool | None = None,
    est_entrepreneur_spectacle: bool | None = None,
    est_ess: bool | None = None,
    est_finess: bool | None = None,
    est_organisme_formation: bool | None = None,
    est_patrimoine_vivant: bool | None = None,
    est_qualiopi: bool | None = None,
    est_rge: bool | None = None,
    est_siae: bool | None = None,
    est_administration: bool | None = None,
    est_societe_mission: bool | None = None,
    est_uai: bool | None = None,
    id_convention_collective: str | None = None,
    id_finess: str | None = None,
    id_rge: str | None = None,
    id_uai: str | None = None,
    sort_by_size: bool = True,
    nombre_max: int = 1000,
    nom_fichier: str | None = None,
    format: str = "csv",
    colonnes: list[str] | None = None,
) -> dict[str, Any]:
    """Exporte en csv, xlsx (ou excel), ods ou parquet.

    colonnes : noms fournis par colonnes_export_disponibles, dans l’ordre souhaité.
    Sans colonnes, exporte tous les champs. Le bilan indique complet/partiel/echec.
    Une ligne représente une entreprise ; les champs d’adresse concernent son siège.
    """
    format = format.lower()
    if format == "excel": format = "xlsx"
    if format not in {"csv", "xlsx", "ods", "parquet"}:
        raise ValueError("Formats acceptés : csv, xlsx, excel, ods, parquet.")
    fieldnames = _validate_columns(colonnes)
    nombre_max = min(max(nombre_max, 1), MAX_EXPORT_RESULTS)
    params = _build_search_params(
        q=q, activite_principale=activite_principale,
        section_activite_principale=section_activite_principale,
        categorie_entreprise=categorie_entreprise, etat_administratif=etat_administratif,
        nature_juridique=nature_juridique,
        code_collectivite_territoriale=code_collectivite_territoriale,
        code_commune=code_commune, code_postal=code_postal, departement=departement,
        region=region, epci=epci, tranche_effectif_salarie=tranche_effectif_salarie,
        nom_personne=nom_personne, prenoms_personne=prenoms_personne,
        type_personne=type_personne,
        date_naissance_personne_min=date_naissance_personne_min,
        date_naissance_personne_max=date_naissance_personne_max,
        ca_min=ca_min, ca_max=ca_max, resultat_net_min=resultat_net_min,
        resultat_net_max=resultat_net_max,
        convention_collective_renseignee=convention_collective_renseignee,
        egapro_renseignee=egapro_renseignee,
        est_achats_responsables=est_achats_responsables, est_alim_confiance=est_alim_confiance,
        est_association=est_association, est_bio=est_bio,
        est_collectivite_territoriale=est_collectivite_territoriale,
        est_entrepreneur_individuel=est_entrepreneur_individuel,
        est_entrepreneur_spectacle=est_entrepreneur_spectacle, est_ess=est_ess,
        est_finess=est_finess, est_organisme_formation=est_organisme_formation,
        est_patrimoine_vivant=est_patrimoine_vivant, est_qualiopi=est_qualiopi,
        est_rge=est_rge, est_siae=est_siae, est_administration=est_administration,
        est_societe_mission=est_societe_mission, est_uai=est_uai,
        id_convention_collective=id_convention_collective, id_finess=id_finess,
        id_rge=id_rge, id_uai=id_uai,
        sort_by_size=sort_by_size, minimal=True,
        include=["siege", "dirigeants", "finances", "complements"],
    )
    rows, meta = await _collect(params, nombre_max)

    _cleanup_exports()
    safe_name = re.sub(r"[^A-Za-z0-9._-]+", "_", nom_fichier or "prospection").strip("._") or "prospection"
    safe_name = re.sub(r"\.(csv|xlsx|ods|parquet)$", "", safe_name, flags=re.I)
    target = EXPORT_DIR / f"{safe_name}_{uuid.uuid4().hex}.{format}"
    await asyncio.to_thread(_write_export, target, rows, fieldnames, format)

    relative_url = f"/exports/{target.name}"
    public_url = f"{PUBLIC_BASE_URL}{relative_url}" if PUBLIC_BASE_URL else relative_url
    return {
        **meta, "expiration_secondes": EXPORT_TTL_SECONDS, "format": format, "colonnes": fieldnames, "fichier": target.name, "chemin_serveur": str(target), "url": public_url,
        "avertissements": _semantic_warning(params),
        "note": "Cet export provient de l'API Recherche d'entreprises. Il ne remplace pas une extraction Sirene exacte à la maille établissement.",
    }

@server.tool()
async def exporter_prospection_csv(
    q: str | None = None,
    activite_principale: list[str] | None = None,
    section_activite_principale: list[str] | None = None,
    categorie_entreprise: list[str] | None = None,
    etat_administratif: str | None = None,
    nature_juridique: list[str] | None = None,
    code_collectivite_territoriale: str | None = None,
    code_commune: list[str] | None = None,
    code_postal: list[str] | None = None,
    departement: list[str] | None = None,
    region: list[str] | None = None,
    epci: list[str] | None = None,
    tranche_effectif_salarie: list[str] | None = None,
    nom_personne: str | None = None,
    prenoms_personne: str | None = None,
    type_personne: str | None = None,
    date_naissance_personne_min: str | None = None,
    date_naissance_personne_max: str | None = None,
    ca_min: int | None = None,
    ca_max: int | None = None,
    resultat_net_min: int | None = None,
    resultat_net_max: int | None = None,
    convention_collective_renseignee: bool | None = None,
    egapro_renseignee: bool | None = None,
    est_achats_responsables: bool | None = None,
    est_alim_confiance: bool | None = None,
    est_association: bool | None = None,
    est_bio: bool | None = None,
    est_collectivite_territoriale: bool | None = None,
    est_entrepreneur_individuel: bool | None = None,
    est_entrepreneur_spectacle: bool | None = None,
    est_ess: bool | None = None,
    est_finess: bool | None = None,
    est_organisme_formation: bool | None = None,
    est_patrimoine_vivant: bool | None = None,
    est_qualiopi: bool | None = None,
    est_rge: bool | None = None,
    est_siae: bool | None = None,
    est_administration: bool | None = None,
    est_societe_mission: bool | None = None,
    est_uai: bool | None = None,
    id_convention_collective: str | None = None,
    id_finess: str | None = None,
    id_rge: str | None = None,
    id_uai: str | None = None,
    sort_by_size: bool = True,
    nombre_max: int = 1000,
    nom_fichier: str | None = None,
) -> dict[str, Any]:
    """Compatibilité : export CSV avec les paramètres historiques."""
    return await exporter_prospection(
        q=q,
        activite_principale=activite_principale,
        section_activite_principale=section_activite_principale,
        categorie_entreprise=categorie_entreprise,
        etat_administratif=etat_administratif,
        nature_juridique=nature_juridique,
        code_collectivite_territoriale=code_collectivite_territoriale,
        code_commune=code_commune,
        code_postal=code_postal,
        departement=departement,
        region=region,
        epci=epci,
        tranche_effectif_salarie=tranche_effectif_salarie,
        nom_personne=nom_personne,
        prenoms_personne=prenoms_personne,
        type_personne=type_personne,
        date_naissance_personne_min=date_naissance_personne_min,
        date_naissance_personne_max=date_naissance_personne_max,
        ca_min=ca_min,
        ca_max=ca_max,
        resultat_net_min=resultat_net_min,
        resultat_net_max=resultat_net_max,
        convention_collective_renseignee=convention_collective_renseignee,
        egapro_renseignee=egapro_renseignee,
        est_achats_responsables=est_achats_responsables,
        est_alim_confiance=est_alim_confiance,
        est_association=est_association,
        est_bio=est_bio,
        est_collectivite_territoriale=est_collectivite_territoriale,
        est_entrepreneur_individuel=est_entrepreneur_individuel,
        est_entrepreneur_spectacle=est_entrepreneur_spectacle,
        est_ess=est_ess,
        est_finess=est_finess,
        est_organisme_formation=est_organisme_formation,
        est_patrimoine_vivant=est_patrimoine_vivant,
        est_qualiopi=est_qualiopi,
        est_rge=est_rge,
        est_siae=est_siae,
        est_administration=est_administration,
        est_societe_mission=est_societe_mission,
        est_uai=est_uai,
        id_convention_collective=id_convention_collective,
        id_finess=id_finess,
        id_rge=id_rge,
        id_uai=id_uai,
        sort_by_size=sort_by_size,
        nombre_max=nombre_max,
        nom_fichier=nom_fichier,
        format="csv",
    )

# ---------------------------------------------------------------------------
# Routes HTTP annexes
# ---------------------------------------------------------------------------

@server.custom_route("/health", methods=["GET"])
async def health(_: Request):
    """Health check simple pour systemd/Tailscale."""
    return JSONResponse(
        {
            "status": "ok",
            "service": "mcp-recherche-entreprises",
            "version": "1.2.0",
            "api": API_BASE_URL,
        }
    )


@server.custom_route("/exports/{filename:str}", methods=["GET"])
async def download_export(request: Request):
    """Téléchargement temporaire des exports."""
    _cleanup_exports()
    filename = Path(
        request.path_params["filename"]
    ).name

    target = EXPORT_DIR / filename

    if not target.exists() or not target.is_file():
        return JSONResponse(
            {"error": "Fichier introuvable"},
            status_code=404,
        )

    return FileResponse(
        target,
        filename=target.name,
        media_type={".csv": "text/csv", ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", ".ods": "application/vnd.oasis.opendocument.spreadsheet", ".parquet": "application/octet-stream"}.get(target.suffix, "application/octet-stream"),
    )


# ---------------------------------------------------------------------------
# Application ASGI
# ---------------------------------------------------------------------------

# Les routes @server.custom_route sont automatiquement reprises ici.
# Ne pas repasser custom_starlette_routes à streamable_http_app().
app = server.streamable_http_app(
    streamable_http_path="/mcp",
    stateless_http=True,
    json_response=True,
    host=HOST,
)


# ---------------------------------------------------------------------------
# Lancement direct
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    uvicorn.run(
        app,
        host=HOST,
        port=PORT,
        log_level="info",
    )
