# 25 suspicious sign-ins

`risk_events.jsonl` and `signins.db` were written by
[login-risk-pipeline](https://github.com/mustafa-akgul/login-risk-pipeline) from the
[Login Data Set for Risk-Based Authentication](https://github.com/das-group/rba-dataset) v1.0.0 by Stephan Wiefling,
Paul René Jørgensen, Sigurd Thunem and Luigi Lo Iacono
([doi:10.1145/3546069](https://doi.org/10.1145/3546069)), licensed under
[CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).

Changes: the 25 highest-scored events were selected, only the records of their accounts were kept, columns were renamed
and reduced, and versions were cut from browser and system names. The label columns were left out.

The data is synthesized from real sign-in behaviour. Its values are artificial, and its authors warn against using it in
production systems.

`CASE-RISK-213113.md` is the package that `python -m proofline signin --risk RISK-213113` writes. Times in its audit
section depend on when it was run.
