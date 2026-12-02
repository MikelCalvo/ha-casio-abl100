import json
from tests.dashboard.test_streamlined import generator, modern_registry, ENTRY, walk


def test_primary_action_buttons_are_compact_without_footer():
    main, = generator().build_dashboard(modern_registry(), ENTRY)["views"]
    buttons = [n for n in walk(main) if n.get("type") == "button"]
    assert buttons and all(n.get("action_name") or n.get("show_icon") is False for n in buttons)
    assert all(n.get("action_name") or n.get("show_name") is True for n in buttons)
    rendered = json.dumps(main, ensure_ascii=False)
    assert "CNCT" in rendered and "cambios" in rendered
    assert rendered.count('"type": "markdown"') == 1
    assert 'son borradores, incluso sin conexión' not in rendered
