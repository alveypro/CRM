# IQ/OQ/PQ Validation Package

- Generated at: 2026-02-22 07:20:59
- Scope: Xinnai CRM after-sales system

## IQ (Installation Qualification)
- Backend migrations runnable
- `python3 backend/manage.py check` passes
- Required cron command available: `run_enterprise_jobs`

## OQ (Operational Qualification)
- Main service workflow validated (create -> triage -> warranty -> repair -> close)
- Compliance workflow validated (Adverse Event -> CAPA -> Recall -> UDI trace)
- Security/auth constraints validated (token-based auth and role boundaries)

## PQ (Performance Qualification)
- Enterprise acceptance suite
- End-to-end suite
- Role operation suite
