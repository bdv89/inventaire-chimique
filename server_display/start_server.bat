@echo off
cd /d "%~dp0"
REM Ecriture ouverte sans mot de passe (choix metier intranet) : --edit-password n'est plus requis.
REM Voir docs/server-operation.md (section "Decisions de deploiement").
.\venv\Scripts\python run.py --db inventory.sqlite --port 8000
