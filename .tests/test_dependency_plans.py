import unittest
from unittest.mock import patch
from installer_runtime.common.dependency_actions import dependency_order
from installer_runtime import server


class DependencyPlanTests(unittest.TestCase):
    def setUp(self):
        self.entries = [{'name': 'base', 'requires': []}, {'name': 'middle', 'requires': ['base']},
                        {'name': 'other', 'requires': ['base']}, {'name': 'app', 'requires': ['middle', 'other']}]

    def test_installation_orders_missing_prerequisites_once(self):
        self.assertEqual(dependency_order(self.entries, 'app', set(), 'install'), ['base', 'middle', 'other', 'app'])
        self.assertEqual(dependency_order(self.entries, 'app', {'base'}, 'install'), ['middle', 'other', 'app'])

    def test_uninstall_orders_transitive_installed_dependents_first(self):
        installed = {e['name'] for e in self.entries}
        self.assertEqual(dependency_order(self.entries, 'base', installed, 'uninstall'), ['app', 'middle', 'other', 'base'])
        self.assertEqual(dependency_order(self.entries, 'base', {'base', 'app'}, 'uninstall'), ['app', 'base'])

    def test_missing_registration_and_cycles_are_reported(self):
        with self.assertRaisesRegex(ValueError, 'prerequisite'):
            dependency_order([{'name': 'app', 'requires': ['missing']}], 'app', set(), 'install')
        with self.assertRaisesRegex(ValueError, 'cycle'):
            dependency_order([{'name': 'a', 'requires': ['b']}, {'name': 'b', 'requires': ['a']}], 'a', set(), 'install')

    def test_confirmation_plan_names_affected_projects(self):
        items = [{**entry, 'kind': 'recipe', 'installed': True, 'projects': [{'name': 'Project A'}]} for entry in self.entries]
        with patch.object(server, 'dependency_catalog', return_value={'items': items}):
            plan = server.dependency_operation_plan({'name': 'base', 'kind': 'recipe', 'operation': 'uninstall'})
        self.assertEqual(plan['order'], ['app', 'middle', 'other', 'base'])
        self.assertEqual(plan['projects'], ['Project A'])

    def test_changed_removal_plan_is_rejected_before_starting_a_worker(self):
        items = [{**entry, 'kind': 'recipe', 'installed': True, 'projects': []} for entry in self.entries]
        with patch.object(server, 'dependency_catalog', return_value={'items': items}), patch.object(server.subprocess, 'Popen') as worker:
            with self.assertRaisesRegex(ValueError, 'updated dependency removal plan'):
                server.start_run({'action': 'uninstall-dependency', 'name': 'base', 'kind': 'recipe', 'plan': ['base']})
            worker.assert_not_called()

    def test_changed_installation_plan_requires_a_fresh_confirmation(self):
        items = [{**entry, 'kind': 'recipe', 'installed': False, 'projects': []} for entry in self.entries]
        with patch.object(server, 'dependency_catalog', return_value={'items': items}), patch.object(server.subprocess, 'Popen') as worker:
            with self.assertRaisesRegex(ValueError, 'updated dependency installation plan'):
                server.start_run({'action': 'install-dependency', 'name': 'app', 'kind': 'recipe', 'plan': ['app']})
            worker.assert_not_called()
