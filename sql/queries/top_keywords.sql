-- Top 20 keywords by number of articles that mention them (all time).
SELECT keyword, count(*) AS articles
FROM article_keywords
GROUP BY keyword
ORDER BY articles DESC, keyword
LIMIT 20;
