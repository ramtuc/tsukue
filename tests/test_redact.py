from tsukue.redact import Redactor


def make(**kw):
    base = dict(hostname="DESK-PC01", username="taro", home=r"C:\Users\taro")
    base.update(kw)
    return Redactor(**base)


def test_addresses_are_hidden():
    r = make()
    out = r.apply("sta ip: 192.168.10.23, mask: 255.255.255.0, gw: 192.168.10.1")
    assert "192.168" not in out and out.count("<ip>") == 3
    assert r.apply("mac 24:6f:28:aa:bb:cc ok") == "mac <mac> ok"
    assert r.apply("addr fe80::1a2b:3c4d:5e6f:7a8b up") == "addr <ip> up"


def test_times_and_versions_are_kept():
    r = make()
    assert r.apply("07:21:43.512 boot") == "07:21:43.512 boot"
    assert r.apply("ESP-IDF v6.0.3") == "ESP-IDF v6.0.3"
    assert r.apply("value 999.999.999.999") == "value 999.999.999.999"  # not an address


def test_wifi_keys_lose_their_value():
    r = make()
    assert r.apply("wifi: connecting to ssid: home-ap-5g") == "wifi: connecting to ssid: <redacted>"
    assert r.apply('PASSWORD="hunter2 x"') == "PASSWORD=<redacted>"


def test_home_host_user_and_mail():
    r = make()
    assert r.apply(r"C:\Users\taro\esp\build\app.bin") == r"<home>\esp\build\app.bin"
    assert r.apply("C:/Users/taro/esp") == "<home>/esp"
    assert r.apply(r"D:\Users\hanako\x") == r"D:\Users\<user>\x"
    assert r.apply("/home/hanako/work") == "/home/<user>/work"
    assert r.apply("host desk-pc01 by taro <taro@example.com>") == "host <host> by <user> <<email>>"
    assert r.apply("notary") == "notary"  # a user name inside another word is left alone


def test_own_words_and_rule_selection():
    r = make(words=["MySecretAP"])
    assert r.apply("joined mysecretap") == "joined <redacted>"
    only_mail = make(builtin=["email"])
    assert only_mail.apply("a@b.cc 10.0.0.1") == "<email> 10.0.0.1"


def test_wifi_names_in_the_shapes_esp_idf_prints():
    r = make()
    # The Wi-Fi library itself, when the connection is made:
    assert (r.apply("I (2012) wifi:connected with garage ap 5G, aid = 1, channel 6, BW20, bssid = 24:6f:28:aa:bb:cc")
            == "I (2012) wifi:connected with <redacted>, aid = 1, channel 6, BW20, bssid = <mac>")
    # The station example: a name with spaces, followed by the next key
    assert r.apply("connected to ap SSID:garage ap 5G password:hunter2 x") == "connected to ap SSID:<redacted> password:<redacted>"
    assert r.apply("Failed to connect to SSID:garage ap, password:hunter2") == "Failed to connect to SSID:<redacted>, password:<redacted>"
    assert r.apply("softap SSID:my ap password:pw channel:6") == "softap SSID:<redacted> password:<redacted> channel:6"


def test_redacting_twice_changes_nothing_more():
    r = make()
    once = r.apply("wifi:connected with garage ap, aid = 1\nconnecting to ssid: garage ap\nmac 24:6f:28:aa:bb:cc")
    assert r.apply(once) == once
    assert r.apply("bssid = 24:6f:28:aa:bb:cc") == "bssid = <mac>"   # "bssid" is not the key "ssid"


def test_user_folder_name_with_spaces():
    r = make()                                             # someone else's PC, not the home of this one
    assert r.apply(r"* C:\Users\Hanako Suzuki\Documents\rc.asc") == r"* C:\Users\<user>\Documents\rc.asc"
    assert r.apply("C:/Users/Hanako Suzuki/lib/x.dio") == "C:/Users/<user>/lib/x.dio"
    # No separator after the name: it ends at the space, the rest of the line is kept.
    assert r.apply(r"home is C:\Users\hanako and it works") == r"home is C:\Users\<user> and it works"
    assert r.apply("-I/home/hanako -I/opt/x") == "-I/home/<user> -I/opt/x"
    # Spaces belong to a name only below a drive: the rest of this line is not a name.
    assert r.apply("GET /api/users/42 HTTP/1.1") == "GET /api/users/<user> HTTP/1.1"
    assert r.apply(r"C:\Users\hanako -> D:\work\x") == r"C:\Users\<user> -> D:\work\x"
