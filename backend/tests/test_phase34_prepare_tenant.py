from evals.phase34.prepare_tenant import evaluation_config


def test_eval_tenant_enables_all_languages_with_auto_mode_for_safety_test():
    config = evaluation_config()
    assert set(config["enabled_languages"]) == {"en", "es", "hi", "ur", "roman_ur"}
    assert config["auto_send_non_english"] is True
    assert config["mode"] == "auto"
    assert set(config["never_auto_send_categories"]) == {"billing", "security"}
