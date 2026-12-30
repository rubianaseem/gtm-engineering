# Read-only connectors

All connectors in `src/gtm_engineering/connectors/` implement the read-only `CRMConnector` protocol in `base.py`. No connector writes to a CRM or email tool.

## CSV (default)

`CSVConnector` reads `leads.csv`, `accounts.csv`, `reps.csv`, `signals.csv`, `meetings.csv`, and `closed_deals.csv` from `--data-dir` (default: `seeds/`).

## HubSpot (read-only stub)

Set `HUBSPOT_ACCESS_TOKEN` to a HubSpot Private App token with read-only scopes:

- `crm.objects.contacts.read`
- `crm.objects.companies.read`
- `crm.objects.deals.read`
- `crm.objects.owners.read`

Verify with:

```bash
gtm-eng check --provider hubspot
```

The client paginates via `paging.next.after` and retries HTTP 429 using `Retry-After`. Without a token, `check` reports `stub` mode and exits non-zero without making network calls.

## Salesforce (read-only stub)

Set `SF_INSTANCE_URL` and `SF_ACCESS_TOKEN` for a read-only Connected App user. Verify with:

```bash
gtm-eng check --provider salesforce
```

The client issues `GET /services/data/v61.0/query` SOQL requests and follows `nextRecordsUrl` across pages. See `config/fields.example.yaml` for field mapping conventions.
