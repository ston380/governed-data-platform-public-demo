"""Ask the data: plain-language questions answered from the semantic layer.

A question goes to Claude on Amazon Bedrock, which may only choose from the governed metrics and
dimensions (catalog.py). MetricFlow turns that choice into SQL (compiler.py), Athena runs it in its
own workgroup under a read-only gold identity (athena.py), and the reply is a template: the chosen
metrics, the SQL and the rows (handler.py). The model writes no SQL and no text that is shown.
"""
