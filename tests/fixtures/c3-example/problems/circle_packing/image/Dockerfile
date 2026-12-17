# The judge image of circle_packing: Python 3.12 with numpy and scipy, so a judge installs nothing when it starts.
# Published as ghcr.io/c3-research/judge-circle-packing:<hash of this folder>, the image evaluator.yaml names
# (src/c3_swarms/judge_images.py builds and pushes it; CI only checks that it builds).
FROM python:3.12-slim-bookworm

RUN python3 -m pip install --no-cache-dir -q numpy==2.2.6 scipy==1.15.3
