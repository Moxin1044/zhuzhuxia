import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock

from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from app.engine.context import RunContext
from app.engine.data_shape import discover_json_lists, map_record, read_json_source
from app.engine.nodes import n_data_store, n_extract_json
from app.engine.runtime import Runtime
from app.engine.selector import json_get
from app.models import Base, Project, Record, Run


def extraction_runtime(source):
    return SimpleNamespace(input=source, previous={'id': 'upstream'}, vars={}, record={}, node_outputs={},
                           json_data=None, current_url='https://example.com/data',
                           ctx=SimpleNamespace(items=[], state={}, params={}, emit=MagicMock()))


class JsonExtractionTests(unittest.TestCase):
    def test_response_json_is_detected_and_mapped_without_extra_fields(self):
        rt = extraction_runtime({'json': {'data': [{'title': 'Book', 'price': '12.50', 'active': False, 'rank': 0}]}})
        result = n_extract_json({'config': {'path': '$.data', 'fields': [
            {'name': 'name', 'path': 'title'}, {'name': 'price', 'path': 'price', 'type': 'number'},
            {'name': 'enabled', 'path': 'active'}, {'name': 'rank', 'path': 'rank'},
        ]}}, rt)
        self.assertEqual(result['output']['items'], [{'name': 'Book', 'price': 12.5, 'enabled': False, 'rank': 0}])
        self.assertEqual(rt.ctx.items, result['output']['items'])

    def test_scalar_values_including_null_are_not_lost(self):
        for value in (False, 0, None, ''):
            with self.subTest(value=value):
                rt = extraction_runtime({'json': {'value': value}})
                result = n_extract_json({'config': {'path': '$.value'}}, rt)
                self.assertEqual(result['output']['items'], [{'value': value}])
                self.assertEqual(result['output']['value'], value)

    def test_json_text_body_and_explicit_source(self):
        rt = extraction_runtime({'body': '{"content":{"value":42}}'})
        self.assertEqual(read_json_source(rt, {}), {'content': {'value': 42}})
        self.assertEqual(n_extract_json({'config': {'source': '{{input.body}}', 'path': '$.content.value'}}, rt)['output']['items'], [{'value': 42}])

    def test_html_response_and_missing_path_report_clear_errors(self):
        with self.assertRaisesRegex(ValueError, '不是有效 JSON'):
            read_json_source(extraction_runtime({'body': '<html>not json</html>'}), {})
        with self.assertRaisesRegex(ValueError, '路径不存在'):
            n_extract_json({'config': {'path': '$.missing'}}, extraction_runtime({'json': {'value': 1}}))

    def test_wildcards_and_nested_field_formats(self):
        data = {'groups': [{'items': [{'value': 0}, {'value': False}]}, {'items': [{'value': 2}]}]}
        self.assertEqual(json_get(data, '$.groups[*].items[*].value'), [[0, False], [2]])
        self.assertEqual(map_record({'name': 'Alice', 'enabled': 'false'}, [
            {'name': 'profile.name', 'path': 'name'}, {'name': 'profile.active', 'path': 'enabled', 'type': 'boolean'}
        ]), {'profile': {'name': 'Alice', 'active': False}})

    def test_nested_lists_are_detected_without_configuring_path(self):
        rt = extraction_runtime({'json': {'data': {'records': [{'id': 1}, {'id': 2}]}, 'status': 'ok'}})
        result = n_extract_json({'config': {}}, rt)
        self.assertEqual(result['output']['items'], [{'id': 1}, {'id': 2}])
        self.assertEqual(result['output']['detected_lists'][0]['path'], '$.data.records')

    def test_dynamic_id_layers_are_not_hard_coded(self):
        data = {'data': {'101': {'items': [{'id': 'p1', 'price': 0}]}, '205': {'items': [{'id': 'p2', 'price': 2}]}}}
        candidate = discover_json_lists(data)[0]
        self.assertEqual(candidate['path'], '$.data.*.items')
        self.assertEqual(candidate['count'], 2)
        self.assertEqual(candidate['keys'], ['101', '205'])
        result = n_extract_json({'config': {'fields': [{'name': 'group_id', 'path': '$key'}, {'name': 'id', 'path': 'id'}]}}, extraction_runtime({'json': data}))
        self.assertEqual(result['output']['items'], [{'group_id': '101', 'id': 'p1'}, {'group_id': '205', 'id': 'p2'}])

    def test_arrays_under_dynamic_ids_are_merged(self):
        data = {'data': {'100': [{'id': 'a'}], '200': [{'id': 'b'}]}}
        self.assertEqual(discover_json_lists(data)[0]['path'], '$.data.*')
        self.assertEqual(n_extract_json({'config': {}}, extraction_runtime({'json': data}))['output']['items'], [{'id': 'a'}, {'id': 'b'}])

    def test_multiple_lists_have_independent_ids_and_formats(self):
        data = {'users': [{'uid': 'u1', 'name': 'Alice'}], 'orders': [{'order_id': 25, 'total': '12.5'}]}
        result = n_extract_json({'config': {'lists': [
            {'id': 'users', 'path': '$.users', 'fields': [{'name': 'id', 'path': 'uid'}, {'name': 'name', 'path': 'name'}]},
            {'id': 'orders', 'path': '$.orders', 'fields': [{'name': 'id', 'path': 'order_id'}, {'name': 'amount', 'path': 'total', 'type': 'number'}]},
        ]}}, extraction_runtime({'json': data}))
        self.assertEqual(result['output']['lists']['users']['items'], [{'id': 'u1', 'name': 'Alice'}])
        self.assertEqual(result['output']['lists']['orders']['items'], [{'id': 25, 'amount': 12.5}])


class StoredFormatTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine('sqlite://')
        Base.metadata.create_all(self.engine)
        self.db = Session(self.engine, expire_on_commit=False)
        self.project = Project(tenant_id='tenant', name='format-test', config={})
        self.db.add(self.project)
        self.db.flush()
        self.run = Run(tenant_id='tenant', project_id=self.project.id)
        self.db.add(self.run)
        self.db.commit()
        self.rt = Runtime(RunContext(self.db, self.run, self.project, None))
        self.rt.previous = {'id': 'extract'}
        self.rt.input = {'items': [{'title': 'Book', 'price': '12.50', 'enabled': False, 'rank': 0, 'unused': 'not saved'}]}

    def tearDown(self):
        self.rt.close()
        self.db.close()
        self.engine.dispose()

    def test_store_writes_exact_selected_fields_and_types(self):
        result = n_data_store({'config': {'fields': [
            {'name': 'name', 'path': 'title'}, {'name': 'price', 'path': 'price', 'type': 'number'},
            {'name': 'active', 'path': 'enabled'}, {'name': 'meta.rank', 'path': 'rank'},
        ]}}, self.rt)
        self.assertEqual(result['output']['created'], 1)
        record = self.db.scalar(select(Record))
        self.assertEqual(record.data, {'name': 'Book', 'price': 12.5, 'active': False, 'meta': {'rank': 0}})

    def test_store_template_keeps_nested_json_and_false_zero(self):
        n_data_store({'config': {'format': {
            'product': {'name': '{{record.title}}', 'enabled': '{{record.enabled}}'},
            'rank': '{{record.rank}}', 'label': '商品：{{record.title}}',
        }}}, self.rt)
        self.assertEqual(self.db.scalar(select(Record)).data, {
            'product': {'name': 'Book', 'enabled': False}, 'rank': 0, 'label': '商品：Book',
        })

    def test_empty_custom_format_does_not_silently_store_raw_fields(self):
        with self.assertRaisesRegex(ValueError, '至少定义一个'):
            n_data_store({'config': {'fields': []}}, self.rt)
        self.assertIsNone(self.db.scalar(select(Record)))


if __name__ == '__main__':
    unittest.main()
