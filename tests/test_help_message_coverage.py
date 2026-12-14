"""Real message-producing source forms must survive the offline catalog build."""
import json
from pathlib import Path

from scripts.update_help_messages import build_catalog, collect_python


def test_dictionary_dispatched_error_titles_are_searchable_messages():
    source = '''
def persistence_failed(self, operation, error):
    title = {'save': 'Save failed', 'open': 'Open failed'}.get(operation, 'File operation failed')
    self.report_error(title, error)
'''
    messages = {text for text, _kind, _source in collect_python(source)}
    assert {'Save failed', 'Open failed', 'File operation failed'} <= messages


def test_unavailable_labels_are_indexed_even_without_a_status_named_receiver():
    source = '''
def update(self):
    self.focal.setText('Focal length unavailable')
    self.best.setText('Best focus unavailable')
    self.banner = QLabel('This editor is stale. Reopen it to edit the current design.')
'''
    messages = {text for text, _kind, _source in collect_python(source)}
    assert 'Focal length unavailable' in messages
    assert 'Best focus unavailable' in messages
    assert 'This editor is stale. Reopen it to edit the current design.' in messages


def test_optimizer_run_state_keeps_its_failure_and_recovery_messages_searchable():
    source = '''
def failed(self, error):
    self.set_run_state('failed', 'Run failed', 'Jitter search failed: '+str(error),
                       'No checkpoint was saved. Start a new run.')
'''
    messages = {text for text, _kind, _source in collect_python(source)}
    assert 'Jitter search failed: {value}' in messages
    assert 'No checkpoint was saved. Start a new run.' in messages


def test_returned_exception_factories_keep_their_runtime_message_template():
    source = '''
def launch_failure(surface):
    return ScientificConditionError(f'Stop aiming failed for surface {surface}')

def calculate(surface):
    raise launch_failure(surface)
'''
    messages = {text for text, _kind, _source in collect_python(source)}
    assert 'Stop aiming failed for surface {value}' in messages


def test_formatted_file_and_table_failures_have_message_explanations():
    from studio.errors import plain_message
    from studio.help_messages import find_message
    from studio.ui.messages import describe_error, describe_result

    displayed = [
        plain_message(PermissionError()),
        plain_message(FileNotFoundError()),
        describe_error(IndexError(), field='Lens table'),
        describe_error(ZeroDivisionError(), field='Radius'),
        describe_result([1, 2]),
    ]
    for text in displayed:
        assert find_message(text) is not None, text


def test_bundled_catalog_matches_current_first_party_sources_and_has_valid_links():
    from studio.help_messages import MESSAGES
    from studio.help_topics import TOPICS

    root = Path(__file__).resolve().parents[1]
    bundled = json.loads((root / 'studio/assets/help/messages.json').read_text(encoding='utf8'))
    assert bundled == build_catalog(root), 'Regenerate messages after changing a user-facing message.'
    assert all(not message.topic or message.topic in TOPICS for message in MESSAGES)
