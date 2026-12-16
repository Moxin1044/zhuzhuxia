import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock

from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from app.engine.context import RunContext
from app.engine.nodes import n_data_store, n_extract_json
from app.engine.runtime import Runtime
from app.engine.selector import json_get, json_matches
from app.models import Base, Project, Record, Run


def runtime(source):
    return SimpleNamespace(input={'json': source}, previous={'id': 'http'}, vars={}, record={}, node_outputs={},
                           json_data=None, current_url='https://example.com/api',
                           ctx=SimpleNamespace(items=[], state={}, params={}, emit=MagicMock()))


class JsonSelectionTests(unittest.TestCase):
    def test_one_leaf_tracks_business_id_after_response_reorders(self):
        config = {'lists': [{'id': 'pick_name', 'path': '$.results', 'filter': {'path': 'id', 'values': [15]},
                             'fields': [{'name': '_value', 'path': '_value'}]}]}
        for rows in (
            [{'id': 34, '_value': 'layout'}, {'id': 15, '_value': 'website'}],
            [{'id': 15, '_value': 'website'}, {'id': 34, '_value': 'layout'}],
        ):
            result = n_extract_json({'config': config}, runtime({'results': rows}))
            self.assertEqual(result['output']['items'], [{'_value': 'website'}])
            self.assertEqual(result['output']['value']['pick_name'], [{'_value': 'website'}])
            self.assertTrue(all('sample' not in candidate for candidate in result['output']['detected_lists']))

    def test_multiple_record_ids_and_only_selected_fields(self):
        rt = runtime({'results': [{'id': 1, 'key': 'A', '_value': 0}, {'id': 2, 'key': 'B', '_value': False}, {'id': 3, 'key': 'C', '_value': None}]})
        result = n_extract_json({'config': {'filter': {'path': 'id', 'values': [1, 3]}, 'fields': [{'name': 'value', 'path': '_value'}]}}, rt)
        self.assertEqual(result['output']['items'], [{'value': 0}, {'value': None}])

    def test_clearing_records_or_fields_does_not_restore_all_data(self):
        for config in ({'filter': {'indexes': []}}, {'fields': []}):
            result = n_extract_json({'config': config}, runtime({'results': [{'id': 1, 'secret': 'not selected'}]}))
            self.assertEqual(result['output']['items'], [])
            self.assertEqual(result['status'], 'empty')

    def test_index_filter_is_global_across_wildcard_groups(self):
        source = {'groups': {'first': {'items': [{'name': 'a'}]}, 'second': {'items': [{'name': 'b'}]}}}
        result = n_extract_json({'config': {'path': '$.groups.*.items', 'filter': {'indexes': [1]}}}, runtime(source))
        self.assertEqual(result['output']['items'], [{'name': 'b'}])

    def test_bottom_list_is_selectable_beyond_discovery_depth(self):
        source = {'deep': [{'value': 0}, {'value': False}]}
        path = '$'
        for index in range(14):
            source = {f'level{index}': source}
        for index in reversed(range(14)):
            path += f'.level{index}'
        path += '.deep'
        result = n_extract_json({'config': {'lists': [{'id': 'pick_deep', 'path': path}]}}, runtime(source))
        self.assertEqual(result['output']['items'], [{'value': 0}, {'value': False}])

    def test_quoted_property_names_are_literal_not_path_syntax(self):
        source = {'a.b': {'with space': [{'x.y': False}]}, '*': 'literal-star'}
        self.assertEqual(json_get(source, '$["*"]'), 'literal-star')
        self.assertEqual(json_matches(source, '$["a.b"]["with space"][0]["x.y"]'), [(False, None)])
        result = n_extract_json({'config': {'path': '$["a.b"]["with space"]', 'fields': [{'name': '["x.y"]', 'path': '["x.y"]'}]}}, runtime(source))
        self.assertEqual(result['output']['items'], [{'x.y': False}])


class SelectionStorageTests(unittest.TestCase):
    def test_unselected_context_records_cannot_leak_into_storage(self):
        engine = create_engine('sqlite://')
        Base.metadata.create_all(engine)
        with Session(engine, expire_on_commit=False) as db:
            project = Project(tenant_id='tenant', name='selection', config={})
            db.add(project)
            db.flush()
            run = Run(tenant_id='tenant', project_id=project.id)
            db.add(run)
            db.commit()
            rt = Runtime(RunContext(db, run, project, None))
            try:
                rt.ctx.items = [{'id': 1, 'extra': 'not selected'}, {'id': 2, 'extra': 'not selected'}]
                rt.input = {'items': [{'name': 'selected'}]}
                n_data_store({'config': {}}, rt)
                self.assertEqual([record.data for record in db.scalars(select(Record))], [{'name': 'selected'}])
            finally:
                rt.close()
        engine.dispose()


if __name__ == '__main__':
    unittest.main()
