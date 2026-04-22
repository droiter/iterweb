#!/usr/bin/env python3
"""
WebInfo Crawler Agent Skill

Crawls webpage lists across multiple pages, extracts item details by clicking links, and filters content by keywords.

Usage:
  agent-skill webinfo-crawler --url <url> --keywords <keywords> [--filters <filters>] [--button <button>]

Parameters:
  --url        Starting URL of the web page
  --keywords   Comma-separated list of keywords to find and click matching links
  --filters    JSON string of filter conditions
  --button     Name of pagination button to click (e.g., "下一页", "Next")

Example:
  agent-skill webinfo-crawler --url "https://example.com/products" --keywords "详情,查看,details" --filters '{"filters":[{"keyword":"Category","value":"Electronics","type":"dropdown"},{"keyword":"Search","value":"laptop","type":"input"}]}' --button "下一页"
"""

import argparse
import json
import subprocess
import time
import re

class WebInfoCrawler:
    def __init__(self):
        self.session_id = f"crawler_{int(time.time())}"
    
    def run_command(self, command):
        """Run agent-browser command"""
        try:
            result = subprocess.run(
                command,
                shell=True,
                capture_output=True,
                text=True,
                timeout=60
            )
            return result.stdout.strip(), result.stderr.strip(), result.returncode
        except Exception as e:
            print(f"Error running command: {e}")
            return "", str(e), 1
    
    def open_browser(self, url):
        """Open browser and navigate to URL"""
        print(f"Opening browser to: {url}")
        stdout, stderr, returncode = self.run_command(f"agent-browser open {url}")
        if returncode != 0:
            print(f"Error opening browser: {stderr}")
            return False
        return True
    
    def get_snapshot(self):
        """Get page snapshot with element references"""
        stdout, stderr, returncode = self.run_command("agent-browser snapshot --format json")
        if returncode != 0:
            print(f"Error getting snapshot: {stderr}")
            return None
        
        try:
            data = json.loads(stdout)
            return data
        except json.JSONDecodeError as e:
            print(f"Error parsing snapshot: {e}")
            return None
    
    def apply_filters(self, filters):
        """Apply filters to the page"""
        if not filters:
            return True
        
        print(f"Applying filters: {json.dumps(filters, indent=2)}")
        
        for filter_item in filters:
            keyword = filter_item.get('keyword')
            value = filter_item.get('value')
            filter_type = filter_item.get('type', 'input')
            
            # Find element containing the keyword
            snapshot = self.get_snapshot()
            if not snapshot:
                continue
            
            # Find filter element
            filter_element = None
            for element in snapshot.get('elements', []):
                text = element.get('text', '').lower()
                if keyword.lower() in text:
                    filter_element = element
                    break
            
            if not filter_element:
                print(f"Filter element for '{keyword}' not found")
                continue
            
            element_ref = filter_element.get('ref')
            if not element_ref:
                print(f"No reference found for filter element '{keyword}'")
                continue
            
            # Apply filter based on type
            if filter_type == 'dropdown':
                # For dropdowns, find and select the option
                stdout, stderr, returncode = self.run_command(
                    f"agent-browser select {element_ref} '{value}'"
                )
            else:  # input
                # For input fields, fill with value
                stdout, stderr, returncode = self.run_command(
                    f"agent-browser fill {element_ref} '{value}'"
                )
            
            if returncode != 0:
                print(f"Error applying filter {keyword}: {stderr}")
        
        # Wait for page to load after applying filters
        time.sleep(2)
        return True
    
    def extract_list_items(self, snapshot):
        """Extract list items from snapshot"""
        items = []
        if not snapshot:
            return items
        
        # Look for common list item patterns
        for element in snapshot.get('elements', []):
            # Check if this is a potential list item
            role = element.get('role', '').lower()
            class_name = element.get('class', '').lower()
            
            if role in ['listitem', 'menuitem'] or \
               any(keyword in class_name for keyword in ['item', 'card', 'product']):
                items.append(element)
        
        # If no specific list items found, return all elements
        if not items:
            items = snapshot.get('elements', [])
        
        return items
    
    def find_matching_links(self, item, keywords):
        """Find links in item that match any of the keywords"""
        
        links = []
        
        # Check if the item itself is a link
        if item.get('role') == 'link':
            link_text = item.get('text', '').lower()
            for keyword in keywords:
                if keyword.lower() in link_text:
                    links.append(item)
                    break
        
        # Check children for links
        children = item.get('children', [])
        for child in children:
            if child.get('role') == 'link':
                link_text = child.get('text', '').lower()
                for keyword in keywords:
                    if keyword.lower() in link_text:
                        links.append(child)
                        break
        
        return links
    
    def extract_detail_content(self, link_element):
        """Extract content from detail page"""
        link_ref = link_element.get('ref')
        if not link_ref:
            return ""
        
        # Click the link
        stdout, stderr, returncode = self.run_command(f"agent-browser click {link_ref}")
        if returncode != 0:
            print(f"Error clicking link: {stderr}")
            return ""
        
        # Wait for page to load
        time.sleep(3)
        
        # Get page content
        stdout, stderr, returncode = self.run_command("agent-browser get html body")
        if returncode != 0:
            print(f"Error getting page content: {stderr}")
            return ""
        
        # Navigate back
        self.run_command("agent-browser back")
        time.sleep(2)
        
        return stdout
    
    def find_pagination_button(self, button_name):
        """Find pagination button"""
        snapshot = self.get_snapshot()
        if not snapshot:
            return None
        
        for element in snapshot.get('elements', []):
            text = element.get('text', '')
            if button_name in text:
                return element.get('ref')
        
        return None
    
    def crawl(self, url, keywords, filters=None, button_name=None):
        """Main crawling function"""
        results = {
            "pages": [],
            "summary": {
                "totalPages": 0,
                "totalItems": 0,
                "matchedItems": 0
            }
        }
        
        # Open browser
        if not self.open_browser(url):
            return results
        
        current_page = 1
        
        while True:
            print(f"Crawling page {current_page}")
            
            # Apply filters (only on first page)
            if current_page == 1 and filters:
                self.apply_filters(filters)
            
            # Get snapshot
            snapshot = self.get_snapshot()
            if not snapshot:
                break
            
            # Extract list items
            items = self.extract_list_items(snapshot)
            page_items = []
            
            for item in items:
                # Find matching links
                links = self.find_matching_links(item, keywords)
                
                for link in links:
                    # Extract detail content
                    content = self.extract_detail_content(link)
                    
                    # Check for keyword matches in content
                    matched_keywords = [kw for kw in keywords if kw.lower() in content.lower()]
                    
                    item_data = {
                        "sourceUrl": url,
                        "detailUrl": link.get('href', ''),
                        "content": content[:500] + "..." if len(content) > 500 else content,
                        "matchedKeywords": matched_keywords,
                        "extractedData": {}
                    }
                    
                    page_items.append(item_data)
            
            # Add page results
            results["pages"].append({
                "url": url,
                "items": page_items
            })
            
            # Update summary
            results["summary"]["totalPages"] = current_page
            results["summary"]["totalItems"] += len(page_items)
            results["summary"]["matchedItems"] += sum(1 for item in page_items if item["matchedKeywords"])
            
            # Find next page
            if button_name:
                next_button_ref = self.find_pagination_button(button_name)
                if next_button_ref:
                    # Click next page button
                    stdout, stderr, returncode = self.run_command(f"agent-browser click {next_button_ref}")
                    if returncode != 0:
                        print(f"Error clicking next page: {stderr}")
                        break
                    
                    # Wait for page to load
                    time.sleep(3)
                    current_page += 1
                else:
                    print("Pagination button not found, stopping")
                    break
            else:
                break
        
        # Close browser
        self.run_command("agent-browser close")
        
        return results

def main():
    parser = argparse.ArgumentParser(description='WebInfo Crawler Agent Skill')
    parser.add_argument('--url', required=True, help='Starting URL of the web page')
    parser.add_argument('--keywords', required=True, help='Comma-separated list of keywords')
    parser.add_argument('--filters', help='JSON string of filter conditions')
    parser.add_argument('--button', help='Name of pagination button')
    
    args = parser.parse_args()
    
    # Parse keywords
    keywords = [kw.strip() for kw in args.keywords.split(',')]
    
    # Parse filters
    filters = None
    if args.filters:
        try:
            filter_data = json.loads(args.filters)
            filters = filter_data.get('filters', [])
        except json.JSONDecodeError as e:
            print(f"Error parsing filters: {e}")
            return
    
    # Initialize crawler
    crawler = WebInfoCrawler()
    
    # Start crawling
    results = crawler.crawl(args.url, keywords, filters, args.button)
    
    # Output results as JSON
    print(json.dumps(results, indent=2, ensure_ascii=False))

if __name__ == '__main__':
    main()