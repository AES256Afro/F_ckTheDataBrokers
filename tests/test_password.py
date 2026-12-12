"""password: is a password in a known leak? Only five characters of its SHA-1 fingerprint leave the computer, and the
password itself is never shown, kept or offered to an AI."""

import contextlib
import hashlib
import io
from pathlib import Path
from unittest import mock

from fuck_data_brokers import cli, commands, mcp_server, menu, prompts

from .support import FdbCase


PASSWORD = 'correct horse battery staple'
FINGERPRINT = hashlib.sha1(PASSWORD.encode()).hexdigest().upper()  # nosec B324: the service's lookup format


def service_says(body):
    answer = mock.MagicMock()
    answer.__enter__.return_value = io.BytesIO(body.encode('ascii'))
    return mock.patch('urllib.request.urlopen', return_value=answer)


PADDING = '0123456789ABCDEF0123456789ABCDEF012:0\r\n' + 'FEDCBA9876543210FEDCBA9876543210FED:7\r\n'


class PasswordTests(FdbCase):
    def check(self, body, typed=PASSWORD):
        with service_says(body) as asked, mock.patch.object(prompts, 'read_prompt', return_value=typed) as prompt, \
                contextlib.redirect_stdout(io.StringIO()) as shown:
            code = cli.main(['password'])
        return code, shown.getvalue(), asked, prompt

    def test_a_leaked_password_is_counted_and_only_five_characters_leave(self):
        code, shown, asked, prompt = self.check(PADDING + FINGERPRINT[5:] + ':3861493\r\n')
        self.assertEqual(code, 0)
        self.assertIn(commands.verdict(3861493), shown)
        request = asked.call_args[0][0]
        self.assertEqual(request.full_url, commands.PWNED_RANGE + FINGERPRINT[:5])
        self.assertEqual(request.get_header('Add-padding'), 'true')
        self.assertNotIn(FINGERPRINT[5:], request.full_url)
        self.assertTrue(prompt.call_args[1].get('secret'), 'typed without being shown')
        self.assertNotIn(PASSWORD, shown)

    def test_a_password_only_padding_matches_was_never_seen(self):
        self.assertEqual(self.check(PADDING)[1].strip().splitlines()[-1], commands.verdict(0))
        with service_says(PADDING + FINGERPRINT[5:] + ':0\r\n'):  # padding can never be the real one, but 0 still means 0
            self.assertEqual(commands.times_leaked(PASSWORD), 0)

    def test_an_answer_that_is_not_a_fingerprint_list_decides_nothing(self):
        for body in ('<html>Sign in to the airport wifi</html>', ''):
            code, shown, _, _ = self.check(body)
            self.assertEqual(code, 1)
            self.assertIn('Nothing was decided', shown)
            self.assertNotIn(commands.verdict(0), shown)

    def test_no_connection_is_said_plainly(self):
        with mock.patch('urllib.request.urlopen', side_effect=OSError('no route to host')), \
                mock.patch.object(prompts, 'read_prompt', return_value=PASSWORD), contextlib.redirect_stdout(io.StringIO()) as shown:
            self.assertEqual(cli.main(['password']), 1)
        self.assertIn('Could not ask Have I Been Pwned (no route to host)', shown.getvalue())

    def test_enter_checks_nothing_and_sends_nothing(self):
        code, shown, asked, _ = self.check(PADDING, typed='')
        self.assertEqual(code, 0)
        asked.assert_not_called()
        self.assertIn('Nothing checked.', shown)

    def test_nothing_is_written_and_no_ai_tool_takes_a_password(self):
        before = sorted(Path(self.folder.name).rglob('*'))
        self.check(PADDING + FINGERPRINT[5:] + ':12\r\n')
        self.assertEqual(sorted(Path(self.folder.name).rglob('*')), before)
        self.assertFalse([tool for tool in mcp_server.TOOLS if 'password' in tool[0]])

    def test_menu_item_holds_no_state(self):
        number = str([key for key, _, _ in menu.MENU].index('password') + 1)
        with service_says(PADDING), mock.patch.object(prompts, 'read_prompt', side_effect=[number, PASSWORD, EOFError]), \
                mock.patch.object(commands.storage, 'load') as load, contextlib.redirect_stdout(io.StringIO()) as shown:
            menu.menu()
        load.assert_not_called()
        self.assertIn(commands.verdict(0), shown.getvalue())
