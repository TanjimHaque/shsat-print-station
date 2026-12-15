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


def test_old_sources_dict_is_migrated_to_list(tmp_path):
    path = tmp_path / "config.json"
    cfg = config_mod.new_config()
    cfg["sources"] = {
        "drive": {
            "enabled": True,
            "folder_id": "abc1234567890",
            "label": "Old Drive",
        },
        "dropbox": {
            "enabled": True,
            "url": "https://www.dropbox.com/scl/fo/x/y?dl=0&rlkey=z",
            "label": "Old Dropbox",
        },
    }
    config_mod.save(str(path), cfg)
    loaded = config_mod.load(str(path))
    assert isinstance(loaded["sources"], list)
    by_id = {source["id"]: source for source in loaded["sources"]}
    assert by_id["drive"]["type"] == "drive"
    assert by_id["drive"]["label"] == "Old Drive"
    assert by_id["dropbox"]["type"] == "dropbox"
    assert by_id["drive"]["enabled"] is True


def test_removed_sources_stay_removed(tmp_path):
    path = tmp_path / "config.json"
    cfg = config_mod.new_config()
    cfg["sources"] = [source for source in cfg["sources"] if source["id"] != "dropbox"]
    config_mod.save(str(path), cfg)
    loaded = config_mod.load(str(path))
    assert [source["id"] for source in loaded["sources"]] == ["drive"]
