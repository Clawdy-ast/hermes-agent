from gateway.choice_assist import ChoiceAssist


def test_modes_and_expiry_are_session_bound():
    c = ChoiceAssist(expiry_seconds=1)
    assert c.set_mode('s', 'once', chat_id='c', topic_id='t', user_id='u').endswith('once.')
    s = c.state_for('s')
    assert s and s.enabled()
    assert c.enabled('s') is True
    s.consume()
    assert s.mode == 'off'
    assert c.enabled('s') is False
    # Different session never inherits state
    assert c.state_for('other') is None


def test_off_and_status():
    c = ChoiceAssist()
    assert c.set_mode('s', 'off', chat_id='c').endswith('off.')
    # `off` is a disabled mode — state_for purges it, enabled() is False
    assert c.enabled('s') is False
    assert c.state_for('s') is None


def test_invalid_mode_rejected():
    c = ChoiceAssist()
    assert c.set_mode('s', 'banana', chat_id='c').startswith('Usage:')


def test_expiry_disables_mode():
    c = ChoiceAssist(expiry_seconds=0.05)
    c.set_mode('s', 'on', chat_id='c')
    assert c.enabled('s') is True
    import time
    time.sleep(0.1)
    assert c.enabled('s') is False
    # state_for purges expired entries
    assert c.state_for('s') is None


def test_consume_once_turns_off():
    c = ChoiceAssist()
    c.set_mode('s', 'once', chat_id='c', topic_id='7', user_id='u')
    assert c.enabled('s') is True
    c.consume_once('s')
    assert c.enabled('s') is False
    # once -> off is a disabled mode, purged by state_for
    assert c.state_for('s') is None


def test_binding_fields_preserved():
    c = ChoiceAssist()
    c.set_mode('s', 'once', chat_id='c', topic_id='7', user_id='u')
    s = c.state_for('s')
    assert s.chat_id == 'c'
    assert s.topic_id == '7'
    assert s.user_id == 'u'


def test_module_has_no_picker_machinery():
    """ChoiceAssist must be a mode/state store only — no outbound picker
    rendering, no option parsing, no pending-interaction registry."""
    import inspect
    import gateway.choice_assist as mod
    members = [n for n, _ in inspect.getmembers(mod) if not n.startswith('_')]
    assert not any('picker' in m.lower() for m in members)
    assert not hasattr(ChoiceAssist, 'maybe_send_picker')
    assert not hasattr(ChoiceAssist, 'options_from_response')
    assert not hasattr(ChoiceAssist, 'picker_metadata')


def test_active_mode_produces_runtime_directive_requiring_native_clarify():
    c = ChoiceAssist()
    c.set_mode('s', 'on', chat_id='c')
    directive = c.runtime_directive('s')
    assert 'Choice Assist mode is on' in directive
    assert 'call the native `clarify` tool' in directive
    assert 'Do not merely print choices' in directive


def test_inactive_mode_produces_no_runtime_directive():
    c = ChoiceAssist()
    assert c.runtime_directive('s') == ''
    c.set_mode('s', 'off', chat_id='c')
    assert c.runtime_directive('s') == ''


def test_real_response_consumes_once_but_sentinels_do_not():
    c = ChoiceAssist()
    c.set_mode('s', 'once', chat_id='c')
    assert c.record_clarify_response('s', '[clarify prompt could not be delivered]') is False
    assert c.enabled('s') is True
    assert c.record_clarify_response('s', '[user did not respond within 5m]') is False
    assert c.enabled('s') is True
    assert c.record_clarify_response('s', 'Take the left door') is True
    assert c.enabled('s') is False


def test_real_response_does_not_consume_on_mode():
    c = ChoiceAssist()
    c.set_mode('s', 'on', chat_id='c')
    assert c.record_clarify_response('s', 'Take the left door') is True
    assert c.enabled('s') is True


def test_choices_is_a_registered_gateway_command():
    """/choices must be in COMMAND_REGISTRY (not cli_only) so it shows in
    /help, the Telegram command menu, and GATEWAY_KNOWN_COMMANDS (which
    also gates slash-access control and command hooks)."""
    from hermes_cli.commands import COMMAND_REGISTRY, GATEWAY_KNOWN_COMMANDS
    entry = next((c for c in COMMAND_REGISTRY if c.name == 'choices'), None)
    assert entry is not None, '/choices missing from COMMAND_REGISTRY'
    assert not entry.cli_only
    assert entry.args_hint == '[on|off|once|status]'
    assert 'on' in entry.subcommands and 'status' in entry.subcommands
    assert 'choices' in GATEWAY_KNOWN_COMMANDS
    assert 'choices' in {n for n, _ in telegram_menu_pairs()}


def telegram_menu_pairs():
    from hermes_cli.commands import telegram_menu_commands
    menu, _ = telegram_menu_commands()
    return menu

