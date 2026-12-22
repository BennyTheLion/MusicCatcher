"""Metadata-only YouTube lookup; obtain an authorized attachment via scdlbot."""
import json
import re
import shutil
import subprocess
from pathlib import Path
from app.services import catalog_flow, deezload, spotify

def normalized(value):
    return spotify.normalize_title(value)

def artist_key(value):
    # Known separator variations in YouTube channel display names.
    return re.sub(r"\s+[|｜i]\s+", " | ", normalized(value))

def matched(item, names):
    if any(catalog_flow.exact_video(item,a,t) for a,t in names):
        return True
    # Complete bilingual titles, including simple space-separated artist/title.
    # Do not accept arbitrary suffixes, covers, live versions or partial matches.
    artists={normalized(a) for a,t in names if a}
    titles={normalized(t) for a,t in names if t}
    actual=normalized(item.get("title"))
    for a in artists:
        for t in titles:
            for sep in (" ", " - ", " : ", ": "):
                if actual in (a+sep+t,t+sep+a):
                    return True
                for other in artists-{a}:
                    if actual in (a+sep+t+sep+other,other+sep+a+sep+t,t+sep+a+sep+other):
                        return True
    return False

def find_video(names):
    # No media is downloaded here. Keep the exact original metadata for validation.
    for artist,title in list(dict.fromkeys(names))[:4]:
        try:
            data=json.loads(catalog_flow._yt(["--flat-playlist","--skip-download","--dump-single-json",
                "ytsearch10:"+artist+" "+title],40).stdout)
            for item in data.get("entries",[]):
                if not item: continue
                vid=item.get("id","")
                if not re.fullmatch(r"[A-Za-z0-9_-]{11}",vid) or not matched(item,names):
                    continue
                print("[LOOKUP] scdlbot video selected:",vid,repr(item.get("title")),flush=True)
                return {"url":"https://www.youtube.com/watch?v="+vid,"title":item.get("title"),
                    "channel":item.get("channel") or item.get("uploader"),"duration":item.get("duration")}
        except Exception as exc:
            print("[LOOKUP] YouTube metadata unavailable:",type(exc).__name__,flush=True)
    return None

def validate_and_save(path,destination,names,candidate,max_bytes):
    path,destination=Path(path),Path(destination)
    if not 0 < path.stat().st_size <= max_bytes: raise ValueError("Invalid attachment size")
    result=subprocess.run(["ffprobe","-v","error","-protocol_whitelist","file,pipe",
        "-show_entries","stream=codec_type,codec_name:format=format_name,duration:format_tags",
        "-of","json",str(path)],capture_output=True,check=True,timeout=30)
    data=json.loads(result.stdout)
    fmt=data.get("format",{})
    stream=next((s for s in data.get("streams",[]) if s.get("codec_type")=="audio"),None)
    duration=float(fmt.get("duration",0))
    if not stream or not 0 < duration <= 14400: raise ValueError("Invalid audio duration")
    expected=candidate.get("duration")
    if expected and abs(duration-float(expected))>max(3,float(expected)*.025):
        raise ValueError("Video duration mismatch")
    tags={k.casefold():v for k,v in fmt.get("tags",{}).items()}
    a,t=artist_key(tags.get("artist")),normalized(tags.get("title"))
    accepted={(artist_key(x),normalized(y)) for x,y in names}
    # scdlbot may use the full video title and publisher channel as tags.
    video_pair=(artist_key(candidate.get("channel")),normalized(candidate.get("title")))
    if all(video_pair): accepted.add(video_pair)
    if (a,t) not in accepted: raise ValueError("Audio tags do not match the selected recording")
    if fmt.get("format_name")=="mp3" and stream.get("codec_name")=="mp3":
        shutil.copyfile(path,destination)
        return False
    # The user-authorized received file may be AAC/M4A or Opus.
    if stream.get("codec_name") not in {"aac","opus","vorbis","flac","mp3"}:
        raise ValueError("Unsupported attachment codec")
    subprocess.run(["ffmpeg","-nostdin","-v","error","-protocol_whitelist","file,pipe",
        "-i",str(path),"-map","0:a:0","-vn","-c:a","libmp3lame","-q:a","2",
        "-metadata","artist="+names[0][0],"-metadata","title="+names[0][1],
        "-fs",str(max_bytes+1),"-y",str(destination)],check=True,timeout=180)
    deezload.check_mp3(destination,*names[0],max_bytes,int(duration*1000))
    return True

def receive(candidate,names,destination,max_bytes,report):
    converted=[]
    def save(path,target):
        converted.append(validate_and_save(path,target,names,candidate,max_bytes))
    deezload.receive(candidate["url"],*names[0],destination,max_bytes,report,
                      bot_username="scdlbot",attachment_handler=save)
    return converted[0]
