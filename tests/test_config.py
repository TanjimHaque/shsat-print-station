from portal import config as config_mod


def test_old_default_brand_is_rebranded(tmp_path):
    path = tmp_path / "config.json"
    cfg = config_mod.new_config()
    cfg["brand"] = "SHSAT Print Station"
    cfg["subtitle"] = "Fall 2026 - Common Core"
    config_mod.save(str(path), cfg)
    loaded = config_mod.load(str(path))
    assert loaded["brand"] == "Tanjim's Khan's Print Station"
    assert loaded["subtitle"] == "SHSAT · Common Core · Regents"


def test_custom_brand_is_kept(tmp_path):
    path = tmp_path / "config.json"
    cfg = config_mod.new_config()
    cfg["brand"] = "Queens Branch Print Desk"
    config_mod.save(str(path), cfg)
    loaded = config_mod.load(str(path))
    assert loaded["brand"] == "Queens Branch Print Desk"
