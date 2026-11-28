#!/usr/bin/env python3
"""Query packaged GitHub discussions without network access.

The environment builder installs this file as get_gh_history.py in the domain history folder for
compatibility with existing prediction instructions. Data lives next to the
installed script in .github/github_issues.json and .github/github_prs.json.
--id returns a complete saved record; --keyword searches titles, authors, and
bodies (not comments) and prints a compact table.
"""
import json
import argparse
import sys
import os
from datetime import datetime

# Get the directory where this script is located
SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))

ISSUE_HISTORY = os.path.join(SCRIPT_DIR, ".github/github_issues.json")
PR_HISTORY = os.path.join(SCRIPT_DIR, ".github/github_prs.json")


def load_json(filepath):
    """Load JSON data from file."""
    try:
        with open(filepath, 'r') as f:
            return json.load(f)
    except FileNotFoundError:
        print(f"Error: File not found: {filepath}", file=sys.stderr)
        sys.exit(1)
    except json.JSONDecodeError as e:
        print(f"Error: Invalid JSON in {filepath}: {e}", file=sys.stderr)
        sys.exit(1)


def search_by_id(data, id_number):
    """Search for an item by its 'number' field."""
    for item in data:
        if item.get('number') == id_number:
            return item
    return None


def search_by_keyword(data, keyword):
    """Search for items containing keyword in title, author, or body (case-insensitive)."""
    keyword_lower = keyword.lower()
    results = []
    
    for item in data:
        # Check title
        if keyword_lower in item.get('title', '').lower():
            results.append(item)
            continue
        
        # Check author
        if keyword_lower in item.get('author', '').lower():
            results.append(item)
            continue
        
        # Check body
        if keyword_lower in item.get('body', '').lower():
            results.append(item)
            continue
    
    return results


def format_date(date_string):
    """Format ISO date string to YYYY-MM-DD."""
    if not date_string:
        return "N/A"
    
    try:
        date = datetime.fromisoformat(date_string.replace('Z', '+00:00'))
        return date.strftime('%Y-%m-%d')
    except:
        return date_string[:10] if len(date_string) >= 10 else date_string


def truncate_string(text, max_length):
    """Truncate string to max_length, adding ... if truncated."""
    if len(text) <= max_length:
        return text
    return text[:max_length - 3] + "..."


def print_table(items):
    """Print items in a formatted table."""
    if not items:
        return
    
    # Convert single item to list
    if not isinstance(items, list):
        items = [items]
    
    # Print header
    print(f"{'ID':<7} {'TITLE':<50} {'CREATED_AT':<25}")
    print("-" * 82)
    
    # Print rows
    for item in items:
        id_str = f"#{item.get('number', 'N/A')}"
        title = truncate_string(item.get('title', ''), 48)
        created_at = format_date(item.get('created_at', ''))
        
        print(f"{id_str:<7} {title:<50} {created_at:<25}")


def main():
    parser = argparse.ArgumentParser(description='Search GitHub PR/issue history')
    parser.add_argument('type', choices=['pr', 'issue'], help='Type: pr or issue')
    parser.add_argument('--id', type=int, help='ID number to search for')
    parser.add_argument('--keyword', type=str, help='Keyword to search for in title, author, or body')
    
    args = parser.parse_args()
    
    # Ensure either --id or --keyword is specified, but not both
    if args.id is None and args.keyword is None:
        parser.error("Either --id or --keyword must be specified")
    if args.id is not None and args.keyword is not None:
        parser.error("Cannot specify both --id and --keyword")
    
    # Select the appropriate file based on type
    if args.type == 'pr':
        filepath = PR_HISTORY
    else:  # issue
        filepath = ISSUE_HISTORY
    
    # Load data
    data = load_json(filepath)
    
    # Search by ID or keyword
    if args.id is not None:
        result = search_by_id(data, args.id)
        
        if result:
            print(json.dumps(result, indent=2))
        else:
            print(f"Error: No {args.type} found with ID {args.id}", file=sys.stderr)
            sys.exit(1)
    else:  # keyword search
        results = search_by_keyword(data, args.keyword)
        
        if results:
            print_table(results)
        else:
            print(f"Error: No {args.type} found with keyword '{args.keyword}'", file=sys.stderr)
            sys.exit(1)


if __name__ == '__main__':
    main()

