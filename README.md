# Governed data platform: public demo

A production-style analytics platform on AWS, built end to end by **Westport Horizon LLC**. Every day it collects data from four sources, lands it in an Apache Iceberg lake on S3 and models it with dbt into a tested star schema and the consolidated financial statements of a nine-company group. Power BI reads those tables; the published report is refreshed by hand, so it can lag the daily data by several days.

**See it in action:** https://demo.westporthorizon.com/
- the Power BI report (a snapshot refreshed by hand, so it may be a few days behind the daily data),
- Ask the data: questions in plain English or Finnish, answered from the semantic layer on the live gold tables,
- the business and technical presentations,
- the dbt docs: lineage from source to report, and the data catalog with every column's classification and contract.

## What it shows
- **Ingestion:** dlt pipelines for two public APIs (ECB exchange rates, Open-Meteo weather) and deterministic generators for the retail chain (49 stores, ~1,200 orders a day) and its ERP (nine legal entities: supplier invoices, payroll, fixed assets, financing).
- **Lakehouse:** Apache Iceberg on S3, with the Glue Data Catalog and Athena engine v3. The layers are bronze (raw), silver (incremental `MERGE`, SCD2 history) and gold (star schema).
- **Quality:** 99 dbt data tests on every run, including checks that every journal and balance sheet balances, the two cash flow methods agree and statement revenue matches the sales report. Every change gets a full CI build in throwaway schemas.
- **Finance:** every sale, supplier invoice, payroll run and asset becomes a general ledger entry. dbt builds the income statement, balance sheet and cash flow (direct and indirect) per company, with intercompany eliminations and euro translation (IAS 21).
- **Reporting:** Power BI in Import mode, with four pages (Overview, Trends, Financials, Financial analysis), 192 DAX measures and custom tooltips.
- **Semantic layer:** 93 metrics defined once with MetricFlow on the gold layer, financial-statement analysis included; the 77 that mirror a Power BI measure are checked against it in CI.
- **Ask the data:** a Lambda function lets visitors ask in plain language. Claude (Haiku 4.5 on Amazon Bedrock, EU) only picks metric and dimension names from the semantic layer; MetricFlow writes the SQL and Athena runs it under a gold-only role. Questions are capped per day and never stored.
- **Governance:**
  - one identity per role, with least privilege and its own Athena workgroup;
  - every column described and classified (public, internal, confidential, PII), with personal and confidential data hidden column by column through Lake Formation;
  - the gold layer published as dbt data contracts, with owners, access levels and CI that blocks breaking changes;
  - retention rules, and verified erasure on request across every layer and snapshot;
  - all data stored and queried in the EU (eu-west-1), and the chat's model run in EU regions only;
  - no stored CI secrets (OIDC).
- **Operations:** daily GitHub Actions run, infrastructure as code (Terraform), about $1.20–2.40/month in AWS costs, not counting the Ask the data chat.

## Stack
dlt · Amazon S3 · Apache Iceberg · AWS Glue · Amazon Athena · AWS Lake Formation · dbt Core (dbt-athena) · MetricFlow · Amazon Bedrock · AWS Lambda · Terraform · GitHub Actions on AWS CodeBuild · Power BI (Import mode)

To stay free, the demo refreshes Power BI by hand. In production, Athena would feed Power BI on a schedule through a managed data gateway. Where BI is central and many people query live data, a warehouse with a native Power BI connector, such as Snowflake, removes the gateway entirely.

**All data is synthetic.** The "Westport Coffee" chain and its customers are generated; exchange rates and weather are real public data.

## Beyond this demo
This project is deliberately lean: a complete, automated and governed data platform that runs for about $1.20–2.40 a month in cloud costs (the optional Ask the data chat comes on top). It shows how much a well-designed platform can deliver on a modest budget.

Westport Horizon LLC also delivers **enterprise-grade data platforms on Snowflake** and other leading cloud data platforms, for organisations that need greater scale, stricter security and compliance controls, and an operating model that fits their teams.

Whatever your scope and budget, we're ready to build a robust data platform around your business needs, and to hand it over documented so your team can run it with confidence.

**Let's talk:** email [vesa.valinen@westporthorizon.com](mailto:vesa.valinen@westporthorizon.com) · [LinkedIn](https://fi.linkedin.com/in/vesavalinen)

© 2026 Westport Horizon LLC. All rights reserved. The code is shared for viewing as a portfolio showcase; no licence to use or copy it is granted.
