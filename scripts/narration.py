"""
narration.py - voiceover + caption text for the demo video, one entry per scene.

    python scripts/narration.py      -> video_build/scene_XX.wav + video_build/durations.json

Uses the offline Windows text-to-speech voice (System.Speech), so nothing is downloaded.
`say` is what the voice reads (numbers spelled out so they are pronounced well),
`caption` is what appears as subtitles.
"""
import json
import os
import subprocess
import wave

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
BUILD = os.path.join(ROOT, "video_build")

SCENES = [
    ("01", "This is Project 20 for CS3001 Computer Networks, by Samana Rizvi and Fizza Batool. "
           "We built an HTTP 1.1 web server and a caching proxy directly on TCP sockets in Python, "
           "without any HTTP libraries, and measured how persistent connections and caching change page load time.",
     "This is Project 20 for CS3001 Computer Networks, by Samana Rizvi and Fizza Batool. "
     "We built an HTTP/1.1 web server and a caching proxy directly on TCP sockets in Python, "
     "without any HTTP libraries, and measured how persistent connections and caching change page load time."),
    ("02", "Our routed topology uses two Windows laptops as routers. Laptop A is router R1, "
           "with the client subnet and the proxy subnet. Laptop B is router R2, with the origin server subnet. "
           "The shared Wi-Fi network is the transit subnet between the two routers.",
     "Our routed topology uses two Windows laptops as routers. Laptop A is router R1, with the client subnet "
     "(192.168.10.0/24) and the proxy subnet (192.168.20.0/24). Laptop B is router R2, with the origin server "
     "subnet (192.168.30.0/24). The shared Wi-Fi network is the transit subnet between the two routers."),
    ("03", "In PowerShell on router R1, we show the static route to the server subnet through Laptop B, "
           "and IP forwarding enabled on every interface. Traceroute reaches the server in two hops, "
           "through router R2, and a ping from the client subnet succeeds.",
     "In PowerShell on router R1, we show the static route to the server subnet through Laptop B, "
     "and IP forwarding enabled on every interface. Traceroute reaches the server in two hops, "
     "through router R2, and a ping from the client subnet succeeds."),
    ("04", "Using curl, the origin server answers a HEAD request with Content-Length, E-Tag and keep-alive headers, "
           "redirects slash old with 301 Moved Permanently, returns 404 for a missing page, and handles a POST form.",
     "Using curl, the origin server answers a HEAD request with Content-Length, ETag and keep-alive headers, "
     "redirects /old with 301 Moved Permanently, returns 404 for a missing page, and handles a POST form."),
    ("05", "Next, our client loads a page with twenty embedded objects. Non-persistent HTTP 1.0 opens "
           "twenty-one TCP connections. Persistent HTTP 1.1 carries all twenty-one requests on one connection, "
           "so the page loads much faster.",
     "Next, our client loads a page with 20 embedded objects. Non-persistent HTTP/1.0 opens 21 TCP connections. "
     "Persistent HTTP/1.1 carries all 21 requests on one connection, so the page loads much faster."),
    ("06", "Through the caching proxy, the first visit misses and fetches every object from the origin. "
           "The second visit is served entirely from the cache in a few milliseconds, and no request reaches the server.",
     "Through the caching proxy, the first visit misses and fetches every object from the origin. "
     "The second visit is served entirely from the cache in a few milliseconds, and no request reaches the server."),
    ("07", "When cached entries become stale, the proxy revalidates them with conditional GET requests. "
           "The origin replies 304 Not Modified with no body, so nothing is downloaded again. "
           "A manual If-None-Match request shows the same 304.",
     "When cached entries become stale, the proxy revalidates them with conditional GET requests. "
     "The origin replies 304 Not Modified with no body, so nothing is downloaded again. "
     "A manual If-None-Match request shows the same 304."),
    ("08", "Here we capture live traffic on router R1 with tshark. Every request of the persistent page load "
           "uses the same TCP source port, which proves that a single connection was reused.",
     "Here we capture live traffic on router R1 with tshark. Every request of the persistent page load "
     "uses the same TCP source port, which proves that a single connection was reused."),
    ("09", "In Wireshark we open our saved captures. The first trace shows the persistent connection: "
           "one TCP stream with Connection keep-alive. The second trace shows the proxy's conditional requests "
           "answered with 304 Not Modified.",
     "In Wireshark we open our saved captures. The first trace shows the persistent connection: "
     "one TCP stream with Connection: keep-alive. The second trace shows the proxy's conditional requests "
     "answered with 304 Not Modified."),
    ("10", "To emulate wide-area delay we used Clumsy, the Windows equivalent of T C net-em. "
           "It delays every packet to and from the server on router R1, adding twenty, one hundred, "
           "and two hundred milliseconds of round-trip time.",
     "To emulate wide-area delay we used Clumsy, the Windows equivalent of tc netem. "
     "It delays every packet to and from the server on router R1, adding 20, 100 and 200 ms of round-trip time."),
    ("11", "We ran each condition three times. Persistent connections were about twice as fast as non-persistent "
           "ones, matching the textbook models of forty-two and twenty-two round trips. A warm cache loaded the "
           "page in about seventeen milliseconds, even with two hundred milliseconds of added delay. Thank you.",
     "We ran each condition 3 times. Persistent connections were about twice as fast as non-persistent ones, "
     "matching the textbook models of 42 and 22 round trips. A warm cache loaded the page in about 17 ms, "
     "even with 200 ms of added delay. Thank you."),
]

PS_TTS = r"""
Add-Type -AssemblyName System.Speech
$s = New-Object System.Speech.Synthesis.SpeechSynthesizer
try { $s.SelectVoice('Microsoft Zira Desktop') } catch {}
$s.Rate = 2
$s.SetOutputToWaveFile($args[0])
$s.Speak([IO.File]::ReadAllText($args[1]))
$s.Dispose()
"""


def main():
    os.makedirs(BUILD, exist_ok=True)
    ps_file = os.path.join(BUILD, "tts.ps1")
    with open(ps_file, "w", encoding="utf-8") as f:
        f.write(PS_TTS)
    durations, captions = {}, {}
    for sid, say, caption in SCENES:
        txt = os.path.join(BUILD, "scene_%s.txt" % sid)
        wav = os.path.join(BUILD, "scene_%s.wav" % sid)
        with open(txt, "w", encoding="utf-8") as f:
            f.write(say)
        subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File",
                        ps_file, wav, txt], check=True)
        with wave.open(wav) as w:
            durations[sid] = round(w.getnframes() / float(w.getframerate()), 2)
        captions[sid] = caption
        print("scene %s: %.1f s" % (sid, durations[sid]))
    with open(os.path.join(BUILD, "durations.json"), "w") as f:
        json.dump(durations, f, indent=1)
    with open(os.path.join(BUILD, "captions.json"), "w", encoding="utf-8") as f:
        json.dump(captions, f, indent=1)
    print("total narration: %.1f s" % sum(durations.values()))


if __name__ == "__main__":
    main()
