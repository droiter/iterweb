---
name: "webinfo-crawler"
description: "Crawls webpage lists across multiple pages, extracts item details by clicking links, and filters content by keywords. Invoke when user needs to scrape structured data from paginated web pages."
type: "agent-skill"
executable: "crawler.py"
language: "python3"
requirements: "requirements.txt"
---

# WebInfo Crawler

This skill crawls paginated web pages to extract structured information.

## Parameters

| Parameter | Type | Required | Description |
|-----------|------|----------|-------------|
| `url` | string | Yes | Starting URL of the web page |
| `webKeywords` | string[] | Yes | List of keywords to find and click matching links |
| `filters` | Filter[] | No | List of filter conditions to apply |
| `buttonName` | string | No | Name of pagination button to click (e.g., "下一页", "Next") |

### Filter Object

```json
{
  "keyword": "string",
  "value": "string",
  "type": "dropdown" | "input"
}
```

- `type: "dropdown"` - Select option from dropdown menu by keyword
- `type: "input"` - Enter value into input field

## Workflow

1. **Initialize**: Start at the given URL
2. **Apply Filters**: For each filter in the list:
   - If `type: "dropdown"`: Find dropdown containing the filter's keyword, then select option with `value`
   - If `type: "input"`: Find input field by placeholder/name containing the filter's keyword, then enter `value`
3. **Extract List Items**: Parse current page to find all table/list items
4. **Click Matching Links**: For each item, check if any link contains any keyword from `webKeywords`. If found, click the link
5. **Extract Detail Content**: On detail page, extract all text content
6. **Check Keywords**: Check if extracted content contains any of the specified keywords
7. **Navigate Pagination**: If `buttonName` is provided, click the pagination button and repeat from step 3
8. **Return Results**: Output all extracted data in JSON format

## Output Format

```json
{
  "pages": [
    {
      "url": "string",
      "items": [
        {
          "sourceUrl": "string",
          "detailUrl": "string",
          "content": "string",
          "matchedKeywords": ["string"],
          "extractedData": {}
        }
      ]
    }
  ],
  "summary": {
    "totalPages": 0,
    "totalItems": 0,
    "matchedItems": 0
  }
}
```

## Usage Example

```json
{
  "url": "https://example.com/products",
  "webKeywords": ["详情", "查看", "details"],
  "filters": [
    { "keyword": "Category", "value": "Electronics", "type": "dropdown" },
    { "keyword": "Search", "value": "laptop", "type": "input" }
  ],
  "buttonName": "下一页"
}
```

## Agent Skill CLI Usage

```bash
# Install agent-browser (first time)
npm install -g agent-browser
agent-browser install

# Install Python dependencies
pip install -r .trae/skills/webinfo-crawler/requirements.txt

# Run the crawler
agent-skill webinfo-crawler --url "https://example.com/products" --keywords "详情,查看,details" --filters '{"filters":[{"keyword":"Category","value":"Electronics","type":"dropdown"},{"keyword":"Search","value":"laptop","type":"input"}]}' --button "下一页"
```

## Notes

- The skill uses agent-browser CLI for web automation
- agent-browser must be installed globally: `npm install -g agent-browser && agent-browser install`
- For dynamic pages, agent-browser provides better interaction capabilities than traditional scraping
- Keywords matching is case-insensitive
- Stop condition: When pagination button is not found or disabled