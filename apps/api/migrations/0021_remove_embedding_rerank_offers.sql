-- Embedders and rerankers are outside Heimdall's chat-routing objective.
-- Remove any offers already stored by earlier refreshes.
DELETE FROM core.offers
WHERE offer->>'kind' IN ('embedding', 'reranking');
