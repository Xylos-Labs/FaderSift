# Contributing

FaderSift is a working name; the public name is not final yet.

- Run tests: `python3 -m unittest discover -s tests -v`
- Run the smoke benchmark: `python3 -m fadersift benchmark --suite smoke --out runs/smoke`
- Use generated or openly licensed audio only. Never commit copyrighted stems.
- Warnings must never create approvable actions. Gain proposals stay bounded and human-approved.
- Detector changes need a positive fixture and a hard negative.
- Benchmark threshold changes belong on development families; held-out families are reserved for frozen evaluation.
