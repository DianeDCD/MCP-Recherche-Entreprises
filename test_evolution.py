import asyncio
import csv
import tempfile
import unittest
from datetime import datetime, timezone, timedelta
from email.utils import format_datetime
from pathlib import Path
from unittest.mock import patch, AsyncMock
import sys
import os
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import httpx
import pandas as pd
import server as s


class Evolution(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        env_patch = patch.dict(os.environ, {}, clear=True)
        env_patch.start()
        self.addCleanup(env_patch.stop)
        s._last_request_at = 0
        s._cooldown_until = 0

    async def collect_responses(self, responses, limit=100):
        with patch.object(s, '_search_page', AsyncMock(side_effect=responses)):
            return await s._collect({'q': 'test'}, limit)

    async def test_partial_retains_rows(self):
        rows, meta = await self.collect_responses([
            {'results': [{'siren': str(i)} for i in range(25)], 'total_results': 40},
            s.APIError('HTTP 429')])
        self.assertEqual(len(rows), 25)
        self.assertEqual(meta['pages_parcourues'], 1)
        self.assertEqual(meta['statut'], 'partiel')
        self.assertEqual(meta['erreurs'], ['HTTP 429'])

    async def test_empty_complete(self):
        _, m = await self.collect_responses([{'results': [], 'total_results': 0}])
        self.assertTrue(m['extraction_complete'])
        self.assertEqual(m['pages_parcourues'], 1)

    async def test_limit_is_partial(self):
        rows, m = await self.collect_responses([{'results': [{}]*25, 'total_results': 40}], 10)
        self.assertEqual(len(rows), 10)
        self.assertEqual(m['statut'], 'partiel')
        self.assertEqual(m['pages_parcourues'], 1)

    async def test_short_page_truncated_without_total(self):
        _, m = await self.collect_responses([{'results': [{}]*20}], 10)
        self.assertFalse(m['extraction_complete'])

    async def test_complete_two_pages(self):
        _, m = await self.collect_responses([
            {'results': [{}]*25, 'total_results': 30},
            {'results': [{}]*5, 'total_results': 30}])
        self.assertEqual(m['statut'], 'complet')
        self.assertEqual(m['pages_parcourues'], 2)

    async def test_first_page_failure(self):
        rows, m = await self.collect_responses([s.APIError('réseau')])
        self.assertEqual(rows, [])
        self.assertEqual(m['statut'], 'echec')
        self.assertEqual(m['pages_parcourues'], 0)

    async def test_429_recovery_and_stats(self):
        responses = [httpx.Response(429, headers={'Retry-After': '0'}),
                     httpx.Response(200, json={'results': [], 'total_results': 0})]
        with patch.object(httpx.AsyncClient, 'get', AsyncMock(side_effect=responses)), patch.object(s, 'MIN_REQUEST_INTERVAL', 0):
            _, m = await s._collect({}, 10)
        self.assertEqual(m['appels_api'], 2)
        self.assertEqual(m['reponses_429'], 1)
        self.assertEqual(m['nouvelles_tentatives_429'], 1)
        self.assertTrue(m['extraction_complete'])

    async def test_429_exhaustion(self):
        with patch.object(httpx.AsyncClient, 'get', AsyncMock(return_value=httpx.Response(429, headers={'Retry-After':'0'}))), patch.object(s, 'MIN_REQUEST_INTERVAL',0), patch.object(s,'MAX_API_ATTEMPTS',3):
            _, m = await s._collect({},10)
        self.assertEqual(m['appels_api'],3)
        self.assertEqual(m['statut'],'echec')

    async def test_long_delay_no_early_retry_and_shared_cooldown(self):
        mocked = AsyncMock(return_value=httpx.Response(429,headers={'Retry-After':'3600'}))
        with patch.object(httpx.AsyncClient,'get',mocked):
            with self.assertRaises(s.APIError): await s._api_get('/search',{})
            with self.assertRaises(s.APIError): await s._api_get('/search',{})
        self.assertEqual(mocked.await_count,1)

    def test_retry_after_date_and_fallback(self):
        date = format_datetime(datetime.now(timezone.utc)+timedelta(seconds=20),usegmt=True)
        self.assertGreater(s._retry_delay(date,0),18)
        self.assertEqual(s._retry_delay('invalid',3),8)
        self.assertEqual(s._retry_delay('nan',1),2)

    def test_column_validation(self):
        self.assertEqual(s._validate_columns(['dirigeants','siren']),['dirigeants','siren'])
        for cols in [[],['siren','siren'],['inconnue']]:
            with self.assertRaises(ValueError): s._validate_columns(cols)

    def test_formats_roundtrip_and_empty(self):
        rows=[{'siren':'012345678','nom_complet':'=1+1','siege':{'code_postal':'00123'}}]
        columns=['nom_complet','siren','code_postal_siege']
        with tempfile.TemporaryDirectory() as tmp:
            for fmt in ['csv','xlsx','ods','parquet']:
                path=Path(tmp)/('export.'+fmt)
                s._write_export(path,rows,columns,fmt)
                if fmt=='csv': frame=pd.read_csv(path,sep=';',dtype=str)
                elif fmt=='parquet': frame=pd.read_parquet(path)
                else: frame=pd.read_excel(path,dtype=str,engine='odf' if fmt=='ods' else 'openpyxl')
                self.assertEqual(list(frame.columns),columns)
                self.assertEqual(frame.iloc[0]['siren'],'012345678')
                self.assertEqual(frame.iloc[0]['code_postal_siege'],'00123')
                self.assertEqual(frame.iloc[0]['nom_complet'], '=1+1' if fmt=='parquet' else "'=1+1")
                s._write_export(path,[],columns,fmt)
                self.assertTrue(path.exists())

    async def test_export_and_legacy(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(s,'EXPORT_DIR',Path(tmp)), patch.object(s,'_collect',AsyncMock(return_value=([],{'statut':'complet'}))):
            result=await s.exporter_prospection(format='excel',colonnes=['siren'])
            self.assertEqual(result['format'],'xlsx')
            self.assertEqual(result['colonnes'],['siren'])
            self.assertTrue(Path(result['chemin_serveur']).exists())
            legacy=await s.exporter_prospection_csv()
            self.assertEqual(legacy['format'],'csv')

    async def test_mcp_tools_registered(self):
        tools=await s.server.list_tools()
        names={t.name for t in tools}
        self.assertIn('exporter_prospection',names)
        self.assertIn('colonnes_export_disponibles',names)
        self.assertIn('exporter_prospection_csv',names)

if __name__=='__main__': unittest.main()
