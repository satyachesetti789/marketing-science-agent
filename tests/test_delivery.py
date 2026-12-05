import io
import os
import unittest
from contextlib import redirect_stdout
from unittest.mock import Mock, patch

import agent
from scripts import verify_dispatch as guard


class DeliveryTests(unittest.TestCase):
    def send(self, payload):
        response = Mock(status_code=200)
        response.json.return_value = payload
        with patch.object(agent, 'green_api_base_urls', return_value=['https://example.com']), \
             patch.object(agent, 'check_instance_state', return_value='authorized'), \
             patch.object(agent.requests, 'post', return_value=response):
            return agent.send_whatsapp('1234', 'token', '919876543210', 'test')

    def test_accepted_message_returns_id(self):
        self.assertEqual(self.send({'idMessage': 'message-1'}), 'message-1')

    def test_http_200_without_message_id_is_not_success(self):
        for payload in ({}, {'error': 'failed'}, [], None):
            with self.subTest(payload=payload), self.assertRaises(agent.AgentError):
                self.send(payload)

    def test_failure_annotation_escapes_workflow_commands(self):
        output = io.StringIO()
        with patch.dict(os.environ, {'GITHUB_ACTIONS': 'true'}), redirect_stdout(output):
            agent.log('FAILED (search): 50%\nnext line')
        self.assertIn('::error::FAILED (search): 50%25%0Anext line', output.getvalue())


class GuardTests(unittest.TestCase):
    def test_only_full_send_steps_count(self):
        for name, conclusion, expected in [
            ('Run Marketing Science Agent (run)', 'success', True),
            ('Run Marketing Science Agent (check)', 'success', False),
            ('Run Marketing Science Agent (test-send)', 'success', False),
            ('Run Marketing Science Agent (run)', 'skipped', False),
            ('Send briefing', 'success', True),
        ]:
            with self.subTest(name=name, conclusion=conclusion), patch.object(
                guard, 'api_get', return_value={'jobs': [{'steps': [
                    {'name': name, 'conclusion': conclusion}
                ]}]}
            ):
                self.assertEqual(guard.step_sent_briefing(1, 'token', 'repo'), expected)

    def test_scheduled_success_without_send_does_not_suppress_briefing(self):
        payload = {'workflow_runs': [{'id': 12, 'conclusion': 'success',
                                      'created_at': guard.now_utc().isoformat()}]}
        with patch.object(guard, 'api_get', return_value=payload), \
             patch.object(guard, 'step_sent_briefing', return_value=False) as sent:
            self.assertEqual(guard.delivered_recently('repo', 'token', '13'), (False, ''))
            self.assertEqual(sent.call_count, 2)


if __name__ == '__main__':
    unittest.main()
