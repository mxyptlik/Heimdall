-- Embedders and rerankers are outside Heimdall's chat-routing objective.
-- Remove any offers already stored by earlier refreshes.
-- Their change log rows reference them, so those go first.
DELETE FROM core.offer_changes
WHERE (connection, offer_id) IN (
  SELECT connection, id FROM core.offers
  WHERE offer->>'kind' IN ('embedding', 'embeddings', 'reranking', 'rerank')
);
DELETE FROM core.offers
WHERE offer->>'kind' IN ('embedding', 'embeddings', 'reranking', 'rerank');
