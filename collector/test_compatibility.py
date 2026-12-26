import io
import unittest
from unittest.mock import patch

from gf2_bundle import UnsupportedBundle, import_bundle, version_tuple
from report import export
from test_gf2_bundle import HEADERS, make_zip


def read_sample(case='ok',edit=None,**metadata):
    archive=io.BytesIO()
    make_zip(archive,case,metadata=metadata,edit=edit)
    archive.seek(0)
    return import_bundle(archive,True)


LEGACY=dict(exporter_version='1.6.0',account_data_contract=35,packet_export_scope='account_12_only',
            account_packet_coverage=dict(schema_version=1,all_12_decoded_without_error=True))
CURRENT=dict(packet_export_scope='account_13_only',
             account_packet_coverage=dict(schema_version=2,all_13_decoded_without_error=True))


class CompatibilityTests(unittest.TestCase):
    def test_supported_backups_record_actual_version(self):
        base=read_sample('formations')
        for meta in (LEGACY,dict(CURRENT,exporter_version='1.6.1'),CURRENT):
            with self.subTest(meta=meta):
                result=read_sample('formations',**meta)
                self.assertEqual(result['metadata']['sourceVersion'],meta.get('exporter_version','1.6.2'))
                for key in ('dolls','weapons','attachments','formations','warnings'):
                    self.assertEqual(result[key],base[key])

    def test_newer_version_and_extra_columns(self):
        new_columns=list(reversed(HEADERS['dolls.csv']))+['future_field']
        with patch.dict(HEADERS,{'dolls.csv':new_columns}):
            result=read_sample('formations',exporter_version='1.7.10',game_version='4.2.1',
                               edit=lambda d:d['dolls.csv'][0].update(future_field='do not export'),**CURRENT)
        self.assertEqual(result['dolls'],read_sample('formations')['dolls'])
        self.assertIn('newerExporterCompatibleSchema',result['warnings'])
        self.assertEqual(result['metadata']['sourceVersion'],'1.7.10')
        self.assertNotIn('do not export',export(result,None))
        self.assertGreater(version_tuple('1.10.0'),version_tuple('1.9.12'))

    def test_incompatible_or_incomplete_backups(self):
        for fields in (dict(exporter_version='1.5.0'),dict(exporter_version='1.6.0'),dict(exporter_version='1.2.bad'),
                       dict(schema_version=True),dict(schema_version=2),dict(account_data_contract=37),
                       dict(account_data_contract=36.0),dict(account_csv_schema=18),dict(account_csv_schema='17'),
                       dict(account_packet_coverage={'all_13_decoded_without_error':False}),
                       dict(LEGACY,account_packet_coverage=CURRENT['account_packet_coverage']),
                       dict(LEGACY,packet_export_scope='account_13_only'),
                       dict(CURRENT,account_packet_coverage={'schema_version':1,'all_13_decoded_without_error':True})):
            with self.subTest(fields=fields), self.assertRaises(UnsupportedBundle):
                read_sample(**fields)

    def test_required_column_even_on_empty_tables(self):
        with patch.dict(HEADERS,{'formation_slots.csv':['formation_position','slot_position']}):
            with self.assertRaises(UnsupportedBundle):
                read_sample(exporter_version='1.6.3')

    def test_unknown_extension_rows_do_not_break_known_records(self):
        def add_kinds(data):
            data['doll_key_values.csv'].append(dict(doll_id=101,kind='future_key',position=1,value='private'))
            data['equipment_owner_links.csv'].append(dict(kind='future_gear',uid='private'))
            data['formation_slot_equipment_refs.csv'].append(dict(formation_position=1,slot_position=1,
                reference_kind='future_gear',source_field='42',reference_position=1,uid='private'))
        result=read_sample('formations',edit=add_kinds)
        self.assertEqual(result['formations'],read_sample('formations')['formations'])
        self.assertIn('unsupportedEquipmentKind',result['warnings'])
        self.assertNotIn('private',export(result,None))
        with self.assertRaises(ValueError):
            read_sample(edit=lambda d:d['equipment_owner_links.csv'][0].update(kind='future_gear'))

    def test_unknown_rank_is_not_inferred(self):
        result=read_sample(edit=lambda d:d['dolls.csv'][0].update(rank=7,rank_reference_status='catalog_consistent'))
        self.assertEqual(result['dolls'][0]['rank'],7)
        self.assertIsNone(result['dolls'][0]['dupes'])
        self.assertIn('d1:unknownRankRange',result['warnings'])

    def test_new_exporter_cannot_bypass_integrity_checks(self):
        for case in ('modified','mixedstate','badref','count','badslot','interrupted'):
            with self.subTest(case=case),self.assertRaises((ValueError,KeyError)):
                read_sample(case,exporter_version='2.0.0')
