# AI-use disclosure

In line with the CS3001 course policy, we disclose the following use of generative AI.

**Tool:** Anthropic Claude, used through Claude Code (an AI coding assistant) on our own laptop.

**Project design is our own.** We, the students, designed this project ourselves before using the tool
for implementation: the choice of project, the problem statement and objectives, the routed topology with
separate client, proxy and server subnets and its addressing plan, the experimental methodology
(20 / 100 / 200 ms RTT conditions, 3 runs each, page-load / connection / throughput / cache metrics),
the expected outcomes and the division of work, all as set out in our proposal. Claude was used as a tool
to help implement, test and document that design, as listed below.

**What the AI was used for**

| Area | How AI was used |
|---|---|
| Proposal | Formatting and structuring the proposal document to the required template (disclosed in the proposal). |
| Network design | Discussing how to build a 2-router / 3+-subnet topology natively on Windows without VMs. This led to the design where each laptop is a Windows router with loopback-adapter LANs, after GNS3 turned out to need Cisco IOS images and a VM. |
| Code | Generating and debugging the Python socket programs (`src/server.py`, `src/proxy.py`, `src/client.py`, `src/loadgen.py`, `src/http_common.py`, `src/make_site.py`) and the PowerShell setup/capture scripts in `scripts/`. |
| Experiments | Writing the experiment runner and analysis scripts (`experiments/`), which compute the mean, standard deviation and range. |
| Documentation | Drafting the README, `ARCHITECTURE.md`, the step-by-step guide and the report template (`report/build_report.py`). |
| Screenshot annotation | Adding the numbered boxes and explanatory legends to our Wireshark, routing and Clumsy screenshots in `screenshots/`. Every annotation was checked against the capture files with tshark. |
| Demo video | Writing the scripts that run the demo, record the screen and add the voiceover and captions (`scripts/demo_scenes.ps1`, `scripts/record_demo.py`, `scripts/narration.py`). The voiceover is Windows' built-in text-to-speech voice reading AI-drafted narration. |

**What we did ourselves**

* Chose the project, wrote the problem statement and objectives, and planned the addressing in the proposal.
* Set up both laptops as routers, ran the POC, captured all Wireshark traces and took all screenshots,
  and ran every experiment on our own network. All numbers in `results/` and in the report come
  from these runs; none were produced or edited by AI.
* Ran the demo recording on our own two-laptop setup: everything shown in the video is real, live output.
* Reviewed and tested the code, checked the results against the textbook models, and reviewed the
  annotations, report and demo video before submission.

We understand all submitted code and can explain any part of it during the demo/viva.
