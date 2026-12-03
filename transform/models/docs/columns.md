{# Shared column descriptions, used as "{{ doc('<name>') }}" in the model and source YAML.
   Keep each under 255 characters: persist_docs writes them to Glue column comments. #}

{% docs dlt_load_id %}
dlt load package id (Unix timestamp of the load). Identifies the pipeline run that wrote the row; silver picks up only loads newer than its latest one.
{% enddocs %}

{% docs dlt_id %}
Unique row id that dlt assigns to every loaded record.
{% enddocs %}

{% docs fetched_at %}
When the ingestion pipeline called the public API for this record (UTC).
{% enddocs %}

{% docs updated_at %}
Last change of the record in the source system (UTC). Used to keep the latest version and for incremental loads.
{% enddocs %}

{% docs store_id %}
Natural store id from the retail system, e.g. ST001.
{% enddocs %}

{% docs store_key %}
Store key. Joins dim_store.store_key (the store id; empty for head-office lines).
{% enddocs %}

{% docs date_key %}
Date as a yyyymmdd integer. Joins dim_date.date_key.
{% enddocs %}

{% docs customer_id %}
Pseudonymous customer id from the loyalty programme. Not a direct identifier on its own; erased customers are removed or set to null.
{% enddocs %}

{% docs product_id %}
Natural product id (SKU) from the product catalogue.
{% enddocs %}

{% docs order_id %}
Order id from the till or web shop. One order has one or more order lines.
{% enddocs %}

{% docs order_line_id %}
Order line id, unique across all orders.
{% enddocs %}

{% docs entity_id %}
Legal entity id: WCG for the parent, WC + country code for each subsidiary (WCSE), ELIM for consolidation eliminations (gold only).
{% enddocs %}

{% docs currency_code %}
ISO 4217 currency code, upper case (EUR, SEK, DKK, NOK, GBP, PLN, CHF).
{% enddocs %}

{% docs country_code %}
ISO 3166-1 alpha-2 country code, upper case.
{% enddocs %}

{% docs account_code %}
Four-digit general-ledger account code from the chart of accounts.
{% enddocs %}

{% docs eur_rate %}
ECB reference rate for the day: 1 EUR = rate x currency. EUR amounts are local amounts divided by it.
{% enddocs %}

{% docs amount_local %}
Amount in the entity's or document's own currency, two decimals.
{% enddocs %}

{% docs amount_eur %}
Amount translated to EUR.
{% enddocs %}

{% docs month_end_date %}
Last day of the month the row belongs to.
{% enddocs %}

{% docs period_end_date %}
Last day the period covers: the month end, or the latest day with data for the current month.
{% enddocs %}

{% docs statement %}
Statement code: PL income statement, BS balance sheet, CFD cash flow (direct), CFI cash flow (indirect).
{% enddocs %}

{% docs line_code %}
Statement line code, e.g. PL10 Revenue. Joins dim_statement_line.line_code.
{% enddocs %}

{% docs line_type %}
detail (posted), subtotal or total (sum of detail lines), opening or closing (cash at start and end), or heading (a title row with no amount, such as Assets and Equity and liabilities on the balance sheet).
{% enddocs %}

{% docs sort_order %}
Display order of the line within its statement.
{% enddocs %}

{% docs city %}
City name.
{% enddocs %}

{% docs latitude %}
Latitude in decimal degrees (WGS 84).
{% enddocs %}

{% docs longitude %}
Longitude in decimal degrees (WGS 84).
{% enddocs %}

{% docs vat_rate %}
Standard VAT rate of the entity's country, as a fraction (0.24 = 24%).
{% enddocs %}

{% docs income_tax_rate %}
Corporate income tax rate of the entity's country, as a fraction.
{% enddocs %}

{% docs is_parent %}
True for the group parent (WCG), which consolidates the subsidiaries.
{% enddocs %}

{% docs first_name %}
Customer's first name. Direct identifier: hidden from the analyst by Lake Formation, never copied to gold.
{% enddocs %}

{% docs last_name %}
Customer's last name. Direct identifier: hidden from the analyst by Lake Formation, never copied to gold.
{% enddocs %}

{% docs email %}
Customer's email address (lower case in silver). Direct identifier: hidden from the analyst by Lake Formation, never copied to gold.
{% enddocs %}

{% docs birth_year %}
Customer's year of birth. Quasi-identifier: gold reports use the age band.
{% enddocs %}

{% docs segment %}
Loyalty segment: Regular, Loyal or VIP (Guest for the unknown member in gold).
{% enddocs %}

{% docs marketing_opt_in %}
True if the customer has consented to marketing messages.
{% enddocs %}

{% docs signup_date %}
Date the customer joined the loyalty programme.
{% enddocs %}

{% docs home_store_id %}
Store the customer chose as their home store.
{% enddocs %}

{% docs channel %}
Raw sales channel code: in_store, mobile_app or web.
{% enddocs %}

{% docs payment_method %}
Payment method of the order: card, mobile_pay or cash.
{% enddocs %}

{% docs order_status %}
completed, returned or cancelled. Only completed orders count as revenue.
{% enddocs %}

{% docs ordered_at %}
When the order was placed, store local time as recorded by the till (timestamp).
{% enddocs %}

{% docs order_date %}
Calendar date of the order.
{% enddocs %}

{% docs quantity %}
Units sold on the line (at least 1).
{% enddocs %}

{% docs temp_max_c %}
Daily maximum air temperature at 2 m, degrees Celsius.
{% enddocs %}

{% docs temp_min_c %}
Daily minimum air temperature at 2 m, degrees Celsius.
{% enddocs %}

{% docs temp_mean_c %}
Daily mean air temperature at 2 m, degrees Celsius.
{% enddocs %}

{% docs precipitation_mm %}
Daily precipitation sum, millimetres.
{% enddocs %}

{% docs weather_date %}
Date of the weather observation.
{% enddocs %}
