-- Embedders and rerankers are outside Heimdall's chat-routing objective.
-- Remove any offers already stored by earlier refreshes. Offer changes reference
-- offers by (connection, offer_id), so clear those rows first to keep the
-- migration safe on databases that already recorded changes for them.
DELETE FROM core.offer_changes c
USING core.offers o
WHERE c.connection = o.connection
  AND c.offer_id = o.id
  AND lower(coalesce(o.offer->>'kind', '')) IN ('embedding', 'embeddings', 'reranking', 'rerank');
DELETE FROM core.offers
WHERE lower(coalesce(offer->>'kind', '')) IN ('embedding', 'embeddings', 'reranking', 'rerank');
