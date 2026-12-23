"""Provider order for explicitly selected, user-authorized Telegram services."""
from pathlib import Path
import tempfile

def run(jid, artist, title, key, album, shazam_id, bots, priority, fallback):
    from app.services import library, bilingual, catalog_flow, deezload, scdlbot
    enabled = set(bots) & {"deezload", "scdlbot"}
    if not enabled:
        return False
    report = lambda phase: library.set_job(jid, state=phase)
    names=[(artist,title)]
    aliases_checked=False
    spotify_track=None
    needs_confirmation=False
    spotify_checked=False

    def ensure_names():
        nonlocal names, aliases_checked
        if not aliases_checked and shazam_id:
            names=bilingual.aliases(shazam_id,artist,title)
            aliases_checked=True

    def lookup_spotify():
        nonlocal spotify_track, names, needs_confirmation, spotify_checked, aliases_checked
        if spotify_checked: return
        report("spotify_search")
        spotify_checked=True
        if album or shazam_id:
            spotify_track, aliases, needs_confirmation=bilingual.find(artist,title,album,shazam_id)
            if len(aliases)>1:
                names=aliases
                aliases_checked=True
        else:
            spotify_track=catalog_flow.spotify_match(artist,title)

    def try_spotify():
        lookup_spotify()
        if not spotify_track: return False
        if needs_confirmation and not library.wait_album_confirmation(jid,album,spotify_track):
            library.set_job(jid,state="no_match",message="Different album was not approved. No audio downloaded.")
            return True  # Explicit rejection ends the job, as before.
        with tempfile.TemporaryDirectory(prefix="deezload-",dir=library.root()) as folder:
            received=Path(folder)/"received.mp3"
            url=spotify_track["url"]
            library.set_job(jid,state="telegram_waiting",provider="DeezLoad",delivery="Telegram",source_url=url)
            try:
                extra={"aliases":names} if len(names)>1 else {}
                deezload.receive(url,artist,title,received,library.MAX_BYTES,report,spotify_track.get("duration_ms"),**extra)
                library._publish_catalog_file(jid,received,key,artist,title,"DeezLoad","Telegram",False)
                return True
            except Exception as exc:
                print("DeezLoad failed:",type(exc).__name__,str(exc) if isinstance(exc,(ValueError,RuntimeError)) else "",flush=True)
                return False

    def try_youtube():
        report("youtube_search")
        ensure_names()
        candidate=scdlbot.find_video(names)
        if not candidate: return False
        with tempfile.TemporaryDirectory(prefix="scdlbot-",dir=library.root()) as folder:
            received=Path(folder)/"received.mp3"
            library.set_job(jid,state="telegram_waiting",provider="scdlbot",delivery="Telegram",source_url=candidate["url"])
            try:
                converted=scdlbot.receive(candidate,names,received,library.MAX_BYTES,report)
                library._publish_catalog_file(jid,received,key,artist,title,"scdlbot","Telegram",converted)
                return True
            except Exception as exc:
                print("scdlbot failed:",type(exc).__name__,str(exc) if isinstance(exc,(ValueError,RuntimeError)) else "",flush=True)
                return False

    order=["scdlbot","deezload"] if priority=="youtube" else ["deezload","scdlbot"]
    if priority=="automatic" and enabled=={"deezload","scdlbot"}:
        # Prefer verified original-release metadata; otherwise try video metadata
        # before offering a Spotify compilation. No claim of superior audio quality.
        lookup_spotify()
        if not spotify_track or needs_confirmation:
            order=["scdlbot","deezload"]
    order=[x for x in order if x in enabled]
    if not fallback: order=order[:1]
    print("[DOWNLOAD] Provider priority:",priority,"| Order:",order,"| Fallback:",fallback,flush=True)
    handlers={"deezload":try_spotify,"scdlbot":try_youtube}
    for provider in order:
        library.set_job(jid,provider=None,source_url=None)
        if handlers[provider]():
            return True
    if not fallback:
        library.set_job(jid,state="no_match",provider=None,source_url=None,
                        message="Preferred provider did not return a verified file. Automatic fallback is off.")
        return True
    return False  # Continue to existing independently authorized download sources.
