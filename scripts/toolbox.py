"""Reviewed extensions. Only repository code may declare executable operations."""
import re
import media
from timeline import number,require

# field: version, min, max, FFmpeg filter, option, unit, purpose, test
AUDIO = {
    "lowpass": (1,80,20000,"lowpass","f","Hz","收窄高频，模拟隔墙声或远处声源","test_lowpass"),
    "bass": (1,-12,12,"bass","g","dB","调整低频厚度","test_bass"),
}


def compile_audio(raw):
    result = {key:float(number(raw[key],spec[1],spec[2])) for key,spec in AUDIO.items() if key in raw}
    if "lowpass" in result and "highpass" in raw:
        require(result["lowpass"]>float(number(raw["highpass"],20,500)),"empty passband")
    return result


def filters(values):
    return [f"{spec[3]}={spec[4]}={values[key]}" for key,spec in AUDIO.items() if key in values]


def catalog(check=False):
    available = set()
    if check:
        listing = media.run("ffmpeg","-hide_banner","-filters").decode(errors="replace")
        available = set(re.findall(r"^\s*\S{3}\s+(\w+)\s+\S+->",listing,re.M))
    tools = {}
    for key,(version,lo,hi,flt,option,unit,purpose,test) in AUDIO.items():
        item = dict(version=version,range=[lo,hi],unit=unit,purpose=purpose,
                    source=f"FFmpeg {flt}.{option}",test="tests/test_craft.py::Extensions::"+test)
        if check:
            item["available"] = flt in available
        tools["mix."+key] = item
    return tools
