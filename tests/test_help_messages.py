"""User-visible behavior of the offline message reference."""
from studio.help_messages import MESSAGES, find_message, search_messages


def test_missing_surface_message_explains_the_optical_input_and_recovery():
    message = find_message('The referenced surface was removed.')
    assert message is not None
    assert message.category == 'Jitter optimizer'
    assert 'lens surface' in message.meaning.lower()
    assert any('Allowed changes' in step for step in message.steps)
    assert any('add' in step.lower() for step in message.steps)


def test_actual_progress_values_match_the_catalog_template():
    message = find_message('Final · 53 of 192 samples')
    assert message is not None
    assert '{value}' in message.text
    assert message.kind == 'Status'


def test_activity_timestamp_and_error_prefix_do_not_hide_the_message():
    message = find_message('14:03:22 · Error: The referenced surface was removed. (3x)')
    assert message is not None
    assert message.text == 'The referenced surface was removed.'


def test_specific_error_inside_failure_wrapper_beats_the_generic_wrapper():
    message = find_message('Jitter search failed: The referenced surface was removed.')
    assert message is not None
    assert message.text == 'The referenced surface was removed.'
    assert search_messages('Jitter search failed: The referenced surface was removed.')[0] == message


def test_cpu_fallback_and_ready_explain_the_actual_state():
    message = find_message('CPU backend: CUDA device unavailable')
    assert message is not None
    assert 'CPU' in message.meaning
    assert any('installation check' in step.lower() for step in message.steps)
    ready = find_message('Ready')
    assert ready is not None
    assert 'finished' in ready.meaning
    assert not any('wait for ready' in step.lower() for step in ready.steps)


def test_running_cancel_instruction_is_not_described_as_a_cancelled_job():
    message = find_message('Batch analysis running. Use Cancel calculations to stop.')
    assert message is not None
    assert 'was stopped' not in message.meaning


def test_imported_spectral_samples_are_not_described_as_render_progress():
    message = find_message('Imported 81 samples in µm · source SHA-256 abc123')
    assert message is not None
    assert 'completed' in message.meaning
    assert 'accumulates' not in message.meaning


def test_optional_guidance_abstention_does_not_mark_the_lens_invalid():
    message = find_message('A selected goal has no qualified pretrained head; circle focus, wave/image/flare use measured local search.')
    assert message is not None
    assert message.kind == 'Warning'
    assert 'measured search can still continue' in message.meaning


def test_recovery_actions_are_searchable():
    assert any(message.text == 'The referenced surface was removed.'
               for message in search_messages('refresh list'))


def test_exact_message_outweighs_symptom_words_and_unknown_text_abstains():
    query = 'The referenced surface was removed.'
    assert search_messages(query)[0].text == query
    assert find_message('my pet aardvark had an excellent lunch') is None
    assert find_message('surface') is None


def test_keyword_search_and_limits_work_without_case_or_punctuation_traps():
    messages = search_messages('missing surface')
    assert any(m.text == 'The referenced surface was removed.' for m in messages)
    assert search_messages('THE REFERENCED SURFACE WAS REMOVED!')[0].text.startswith('The referenced surface')
    assert search_messages('surface', limit=3) == search_messages('surface')[:3]
    assert search_messages('surface', limit=0) == []


def test_every_entry_is_actionable_and_stably_identified():
    assert MESSAGES
    assert len({m.key for m in MESSAGES}) == len(MESSAGES)
    assert all(m.text.strip() and m.meaning.strip() and m.steps and m.sources for m in MESSAGES)
    assert all(m.kind in ('Error', 'Warning', 'Status') for m in MESSAGES)
    assert all(m.category and all(step.strip() for step in m.steps) for m in MESSAGES)


def test_collector_keeps_real_native_diagnostics_without_indexing_binding_names():
    from scripts.update_help_messages import collect_native

    source = '''
    if (broken) throw std::runtime_error("OptiX error " + std::to_string(code));
    if (!scene) {error="Scene handle is closed or invalid";return nullptr;}
    m.def("not a system message", work);
    '''
    messages = {text for text, _kind, _source in collect_native(source)}
    assert messages == {'OptiX error {value}', 'Scene handle is closed or invalid'}


def test_collector_does_not_index_ordinary_numeric_controls():
    from scripts.update_help_messages import collect_python

    source = '''
    def update(self, count):
        self.radius.setText("500 mm")
        self.name.setText("Radius")
        self.status.setText(f"Final · {count} of 192 samples")
    '''
    import textwrap

    messages = {text for text, _kind, _source in collect_python(textwrap.dedent(source))}
    assert messages == {'Final · {value} of 192 samples'}
