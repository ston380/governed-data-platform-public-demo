{% docs __overview__ %}
# Westport Coffee data platform: governed data catalog

This catalog documents every table and column of the platform, from the raw sources to the star
schema that the Power BI report reads. It is generated from the dbt project on every pipeline run,
so it always matches what is deployed. **All data is synthetic**: the coffee chain, its customers
and its ERP are generated; exchange rates and weather are real public data.

## Layers

| Layer | Glue database | What it holds | Access |
|---|---|---|---|
| **Bronze** | `sde_bronze` | Raw records as loaded by dlt, append-only | Pipeline; analyst through Lake Formation |
| **Silver** | `sde_silver` | Cleaned, typed, deduplicated; history kept (SCD2 for customers and prices) | dbt `protected`; analyst through Lake Formation |
| **Gold** | `sde_gold` | Star schema and financial statements, contract-enforced | dbt `public`; Power BI reader and analyst |

In the lineage graph the layers are coloured: silver slate, gold dark gold, private finance
postings light gold, and seeds (reference data kept in git) olive. The graph ends at the
**Power BI report** exposure.

## Data classification

Every column carries exactly one **sensitivity** level (`meta.sensitivity`) and any of the
**category tags** below. CI fails a change that adds a column without them.

| Sensitivity | Meaning | Examples | How it is enforced |
|---|---|---|---|
| `public` | Open data, safe to publish | ECB rates, weather, calendar | none needed |
| `internal` | Business data for employees with a need | sales, stores, GL postings | IAM per role and Athena workgroup |
| `confidential` | Row-level sensitive business data | payroll amounts, loan terms | Lake Formation column tag: hidden from the analyst |
| `pii` | Directly identifies a person | customer name and email | Lake Formation column tag: hidden from the analyst; never in gold |

| Tag | Meaning |
|---|---|
| `pii` | Direct identifier of a person |
| `quasi_identifier` | Could identify a person in combination (birth year, home city, sign-up date) |
| `financial` | Monetary amount or rate |
| `location` | Geography (coordinates, city, country, region) |
| `key` | Surrogate, natural or foreign key |
| `technical` | Load and change metadata (`_dlt_load_id`, `updated_at`) |

The classification lives in the dbt YAML next to the column. After every pipeline run the
Lake Formation tags (`sensitivity = internal | confidential | pii`) are applied from it, so the
documentation and the access control can't drift apart. A table that hasn't been tagged yet is
unreadable for the analyst: it fails closed.

**Data minimisation:** gold holds no `pii` or `confidential` columns. Customer names and emails
stay in silver; payroll and loan details reach gold only as general-ledger postings per entity,
store and month.

## Data contracts

Every gold model is a published data contract:

- **Shape:** the contract lists every column with its data type, and dbt checks the query against
  it before building. A mismatch fails the build, so a report never meets an unexpected shape.
- **Keys:** primary and foreign keys are declared on the columns. Athena doesn't enforce them;
  the `unique`, `not_null` and `relationships` data tests do, on every run.
- **Change policy:** removing or retyping a contracted column is a breaking change. CI compares
  each pull request with the production manifest and fails it, so the owner has to agree on the
  change (or add a new model version) first.
- **Freshness:** sources have freshness checks; the pipeline runs daily at 05:30 UTC.

## Ownership and access

| Group | Owner | Owns |
|---|---|---|
| `data_platform` | Data Platform team | ingestion, silver models, tags, retention and erasure |
| `sales_analytics` | Sales and Customer Analytics | sales star schema, customer dimension, Power BI report |
| `finance` | Group Finance | chart of accounts, postings, financial statements |

dbt access levels: gold models are `public`; silver models are `protected` (only this project may
build on them); the finance posting rules are `private` to the finance group.

## Personal data: retention and erasure

- A customer is erased 3 years after their last order or profile change; a superseded profile
  version is deleted 3 years after it was replaced. A weekly job applies the rules.
- An erasure request removes the person from every layer and from the table history (Iceberg
  snapshots), turns their orders into guest orders, and is verified afterwards. Erased customers
  are filtered at ingestion, so a reload can't bring them back.
- All processing and storage stay in the EU (AWS eu-west-1).

## Semantic layer

The core business metrics (net revenue, margin, orders, active customers, rolling 7- and 30-day
figures, and financial-statement analysis such as EBITDA margin, ROE, current ratio and DSO) are defined once on the gold models, in MetricFlow semantic models and metrics,
and can be queried by any dimension with `mf query`. 77 of the 93 metrics mirror a measure of the
Power BI report; CI checks that every one of them matches SQL written from the report's definition.
The time spine `metricflow_time_spine` ends on the last sales date. No personal data is exposed.

## Quality

Data tests run on every build: uniqueness, not-null, accepted values, referential integrity, and
accounting checks (journals balance, the balance sheet balances, the two cash flow methods agree,
consolidation eliminates to zero). A pull request builds the whole project in throwaway schemas
before it can merge.
{% enddocs %}
