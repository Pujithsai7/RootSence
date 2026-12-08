# Vector store options for the history RAG agent: cost comparison

**Status:** paper comparison only. Nothing here was deployed or measured. Prices are US East (N. Virginia),
taken from the AWS pricing pages in December 2026 (sources below). Check them again before you rely on them.

## Workload assumed

- Corpus: postmortems split into chunks. Today it is 6 documents; the sizing assumes **10,000 chunks**, which is
  far more than a portfolio project will ever hold.
- Embeddings: 768 dimensions, float32 (`nomic-embed-text`), about 3 KB per vector, so **~30 MB** in total.
- Queries: about **1,000 a month**, one or two per incident.

## Estimated monthly cost

| Option | How it is billed | Estimate for this workload | Ops burden |
|---|---|---|---|
| **OpenSearch Serverless** (classic vector collection) | $0.24 per OCU-hour, minimum 2 OCUs (1 indexing + 1 search); dev/test mode 0.5 + 0.5 | **~$175/month** in dev/test mode, **~$350/month** with redundancy, before storage | Low: managed, gives hybrid BM25 + k-NN in one engine |
| **S3 Vectors** | $0.06 per GB-month stored, $0.20 per GB uploaded, $2.50 per million queries, plus data processed per TB (tiny at this size) | **under $0.05/month** (about $0.002 storage + $0.0025 queries; about $0.006 one-off upload) | Low: managed, pay per use, no capacity to size |
| **FAISS index file on S3** | S3 Standard storage for one ~30 MB file plus GET requests ($0.0004 per 1,000) | **under $0.01/month** | Medium: you build, version and reload the index; no metadata filters; a full rebuild on every update |
| *Current: in-process (BM25 + embeddings in memory)* | Nothing extra | **$0** | None at 6 documents |

## Recommendation

1. **Keep the in-process index for now.** At 6 to a few hundred documents a vector database adds cost and
   moving parts and doesn't change the results.
2. **If the corpus grows, use S3 Vectors.** It costs about the same as FAISS-on-S3 but is managed (no index
   files to rebuild), and it plugs into Bedrock Knowledge Bases. It would be one more `HistorySource`
   implementation, with no node changes.
3. **Use OpenSearch Serverless only** when you need low-latency hybrid lexical + vector search at real scale.
   Its minimum OCU charge is two to three orders of magnitude more than this workload costs elsewhere. AWS also
   advertises "NextGen" collections that scale to zero, which could change this picture. Not evaluated here.

Lesson for interviews: at small scale the deciding cost is the **fixed minimum** (OpenSearch's OCU floor),
not the per-query price.

## Sources

- [Amazon S3 pricing (S3 Vectors section)](https://aws.amazon.com/s3/pricing/)
- [Amazon OpenSearch Service pricing (Serverless examples)](https://aws.amazon.com/opensearch-service/pricing/)
- [S3 Vectors reduces query charges for large indexes (June 2026)](https://aws.amazon.com/about-aws/whats-new/2026/06/s3-vectors-reduces-query-charges-80-percent-large-indexes)
- [Managing capacity limits for OpenSearch Serverless](https://docs.aws.amazon.com/opensearch-service/latest/developerguide/serverless-scaling.html)
