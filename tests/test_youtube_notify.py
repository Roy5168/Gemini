"""youtube_notify.py 的離線測試：把 http 與送出函式換成假的，
不碰網路也不會真的送訊息。從 repo 根目錄執行：

    python3 tests/test_youtube_notify.py
"""

import os, sys, json, tempfile
os.environ["STATE_FILE"] = tempfile.mktemp(suffix=".json")
os.environ["MODE"] = "latest"
os.environ["YT_CHANNEL_ID"] = "UCtestchannelid00000000"
os.environ["DISCORD_WEBHOOK_URL"] = "https://discord.example/webhook"
sys.path.insert(0, "scripts")
import youtube_notify as m

RSS = b'''<?xml version="1.0" encoding="UTF-8"?>
<feed xmlns:yt="http://www.youtube.com/xml/schemas/2015" xmlns="http://www.w3.org/2005/Atom">
 <entry><yt:videoId>aaaaaaaaaaa</yt:videoId><title>\xe6\x9c\x80\xe6\x96\xb0\xe4\xb8\x80\xe9\x9b\x86</title><author><name>\xe6\xb8\xac\xe8\xa9\xa6\xe9\xa0\xbb\xe9\x81\x93</name></author></entry>
 <entry><yt:videoId>bbbbbbbbbbb</yt:videoId><title>\xe8\x88\x8a\xe7\x89\x87</title><author><name>\xe6\xb8\xac\xe8\xa9\xa6\xe9\xa0\xbb\xe9\x81\x93</name></author></entry>
</feed>'''

sent = []
m.http = lambda url, **kw: RSS
m.send_discord = lambda text: sent.append(text)
m.CHANNELS = [("Discord", ["DISCORD_WEBHOOK_URL"], m.send_discord)]

print("== 第一次執行（只推最新一支）==")
m.main()
assert len(sent) == 1, sent
assert sent[0].endswith("watch?v=aaaaaaaaaaa"), sent
assert "測試頻道" in sent[0]
print(sent[0]); print()

print("== 第二次執行（應去重，不重送）==")
before = len(sent)
m.main()
assert len(sent) == before, "重複推播了！"
st = json.load(open(os.environ["STATE_FILE"]))
assert sorted(st["sent_ids"]) == ["aaaaaaaaaaa", "bbbbbbbbbbb"], st
print("狀態檔:", json.dumps(st, ensure_ascii=False)); print()

print("== 頻道出了兩支新片，應由舊到新一起送 ==")
RSS2 = RSS.replace(b"<entry>", b"<entry><yt:videoId>ddddddddddd</yt:videoId></entry><entry>", 1)
RSS2 = RSS2.replace(b"<entry><yt:videoId>ddddddddddd", b"<entry><yt:videoId>ccccccccccc</yt:videoId></entry><entry><yt:videoId>ddddddddddd", 1)
m.http = lambda url, **kw: RSS2
before = len(sent)
m.main()
new = sent[before:]
assert len(new) == 2, new
assert new[0].endswith("ddddddddddd") and new[1].endswith("ccccccccccc"), new
print("順序正確：舊 -> 新"); print()

print("== 頻道 ID 推導 ==")
m.http = lambda url, **kw: b'{"foo":1,"channelId":"UCabcdefghijklmnopqrstuv","bar":2}'
assert m.resolve_channel_id("https://youtu.be/_dhpQVYcQrc") == "UCabcdefghijklmnopqrstuv"
assert m.video_id_from_url("https://youtu.be/_dhpQVYcQrc?si=TKEbMMm8w9LCReEV") == "_dhpQVYcQrc"
print("OK")
print()
print("== 沒設定任何管道時應報錯 ==")
m.CHANNELS = [("Discord", ["NOPE_URL"], m.send_discord)]
try:
    m.main(); print("FAIL: 沒報錯")
except SystemExit as e:
    print("正確擋下:", str(e)[:40], "...")
print("\n全部測試通過")
