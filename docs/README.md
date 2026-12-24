# ReferHub Documentation

## Maintenance Rule (Living Architecture PDF)
**Every time** a feature, API route, database column/migration, or architectural flow is modified:
1. Update [`docs/architecture.md`](architecture.md) (including the Living Feature Tracker table).
2. Re-run the PDF builder from the repository root:
   ```powershell
   .\backend\.venv\Scripts\python.exe backend\scripts\build_architecture_pdf.py
   ```
3. Verify [`docs/ReferHub_Architecture_and_Features.pdf`](ReferHub_Architecture_and_Features.pdf) reflects the latest state.
