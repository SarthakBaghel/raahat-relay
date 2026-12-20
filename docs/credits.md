# Credits and third-party dependencies

## AI assistance and production tools

- **OpenAI Codex** assisted with project planning, React and Python implementation, AWS verification, test automation, repository documentation and rehearsal assembly and final demo editing. The allocation service uses deterministic search and rules.
- **Kokoro-82M v1.0** generated the AI-voiced guide track locally with the `af_heart` voice. The model is Apache 2.0 and the Kokoro ONNX runtime wrapper is MIT. macOS Samantha supplied scratch narration for the private rehearsal. [Kokoro model card](https://huggingface.co/hexgrad/Kokoro-82M) · [Kokoro ONNX](https://github.com/thewh1teagle/kokoro-onnx)
- **Chrome and DevTools**, the **AWS CLI**, **AWS SAM CLI**, **FFmpeg**, **FFprobe** and **Pillow** were used for development, verification or the rehearsal. The repository references these tools and their outputs. [Chrome DevTools Protocol](https://chromedevtools.github.io/devtools-protocol/) · [AWS SAM CLI](https://github.com/aws/aws-sam-cli) · [FFmpeg](https://ffmpeg.org/) · [Pillow](https://python-pillow.org/)

## Source material

Delhi Urban Shelter Improvement Board (DUSIB) published the directory, dated occupancy reports and winter action plan used for context. The evidence records source URLs, capture times, checksums and one attributed observation. The raw captures and the versioned six-row source snapshot are private. Use the fictional example supplied in this repository to reproduce the directory feature. [Directory](https://delhishelterboard.in/occupancy-report/index-ag2.php) · [Occupancy reports](https://delhishelterboard.in/occupancy-report/index-dt.php) · [Winter Action Plan](https://delhishelterboard.in/main/wp-content/uploads/2026/11/D-636-Winter-Action-Plan-2026-27.pdf) · [Provenance](../evidence/shelter-snapshot.md) · [Synthetic snapshot](../fixtures/synthetic-directory-snapshot.json)

The approximate Jama Masjid neighbourhood reference was used as a coarse context point. It leaves the location of individual entrances unverified. [Landmark reference](https://en.wikipedia.org/wiki/Jama_Masjid,_Delhi)

## Software dependencies

| Dependency | Locked version | Licence |
| --- | --- | --- |
| React | 19.3.1 | MIT |
| React DOM | 19.3.1 | MIT |
| Vite | 7.3.8 | MIT |
| TypeScript | 5.9.3 | Apache-2.0 |
| React and React DOM type definitions | 19.3.4 and 19.3.0 | MIT |

Transitive JavaScript packages and their declared licenses are recorded in the npm lockfile. The backend uses Python’s standard library and the Boto3 SDK supplied by the Lambda runtime. Boto3 is licensed under Apache-2.0. [Dependency lockfile](../frontend/package-lock.json) · [Boto3 licence](https://github.com/boto/boto3/blob/develop/LICENSE)

The project source currently has no repository-wide licence file. Dependency licences continue to apply to their respective packages. The choice of a licence for the project’s own source belongs to the repository owner.
