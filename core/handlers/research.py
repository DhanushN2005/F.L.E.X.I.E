import logging
import re

from utils.path_resolver import PathResolver


def handle_research(orch, c):
    """Research a topic via web search, get LLM summary, optionally save to file."""
    # Extract query and save location
    query, save_path = _parse_research_query(c)

    try:
        from core.search_query import build as _build_query
        query = _build_query(orch, query or c) or query         # a real query, not the spoken sentence (uses the conversation)
    except Exception as _e:  # noqa: BLE001
        logging.debug("[research] query rewrite skipped: %s", _e)

    if not query:
        orch.speak("What would you like me to research?")
        return True

    orch.send_to_ui("STATE", "PROCESSING")

    # Step 1: Search the web
    orch.speak(f"Researching {query}...")
    search_results = _web_search(query)

    if not search_results:                                      # no pages: never pass the model's own memory off as results
        if is_price_query(query):
            orch.speak("The web search gave me nothing, so I can't tell you real prices. Please try again in a moment.")
            return True
        orch.speak("The web search gave me nothing, so this is from what my AI already knows. It may be out of date.")

    # Step 2: Get comprehensive summary from LLM
    if is_price_query(query):
        prompt = (f"The user wants prices or a comparison: {query}\n\nWeb search results:\n{search_results}\n\n"
                  "Answer ONLY from these results. List the specific products or sellers with the price each result shows "
                  "(keep the currency), one per line, cheapest first when you can tell. If a price is not in the results, say "
                  "'price not shown' for it; NEVER invent or estimate a price. If the results contain no usable prices, say that "
                  "plainly and suggest checking the shop's own page. No definitions, no background, under 120 words.")
        summary = orch.brain.ask(prompt, system_override="You report prices exactly as found in the given search results. Never invent numbers. Do not use tools.")
        if summary:
            orch.speak(summary)
            orch.ctx.update(last_response=summary, query=query, last_search=query, current_topic=query)
        else:
            orch.speak("I couldn't find prices for that.")
        return True
    prompt = f"""You are a research assistant providing detailed information. Provide a COMPREHENSIVE summary about: {query}

Web search results for reference:
{search_results or "(none: answer from general knowledge and say plainly when something may be out of date)"}

IMPORTANT: Your response MUST be at least 300 words (about 10-15 lines of text). Do NOT be brief.

Structure your response with these sections:

## Definition & Overview
What is {query}? Provide a clear, detailed definition.

## How It Works / Key Principles
Explain the process, mechanism, or fundamental principles.

## Important Facts & Statistics
Include key data points, numbers, dates, or statistics.

## Real-World Examples
Provide concrete examples of how it's used or applied.

## Benefits & Advantages
Why is it important? What are the key benefits?

## Key Takeaways
Bullet point summary of the most important points.

Write in a clear, informative style. Use headings and bullet points for readability. MINIMUM 300 words."""

    # Use a custom system prompt for research to allow longer responses
    summary = orch.brain.ask(prompt, system_override="You are a research assistant. Provide detailed, comprehensive responses with at least 300 words. Do NOT be brief. Do not use any tools or functions - just return the text response.")

    if not summary and search_results:                          # no AI to write it up: the pages' own words are still useful
        orch.speak("My AI service is busy, so here is what the pages say. " + " ".join(search_results.split())[:700])
        return True
    if not summary:
        orch.speak("I couldn't find enough information about that topic.")
        return True

    # Step 3: Save to file if requested
    if save_path:
        try:
            resolver = PathResolver()
            file_path = resolver.resolve(save_path)

            # Ensure the directory exists
            import os
            os.makedirs(file_path, exist_ok=True)

            # Generate filename from query
            filename = _generate_filename(query)
            from engines.files import FileManager
            full_path = FileManager._unique_path(os.path.join(file_path, filename))      # an older one is kept

            # Write the content
            with open(full_path, 'w', encoding='utf-8') as f:
                f.write(f"Research: {query}\n")
                f.write("=" * 60 + "\n\n")
                f.write(summary)

            orch.speak(f"Research saved to {full_path}")
            orch.ctx.update(last_path=full_path, last_response=summary)
        except Exception as e:
            logging.debug("[core/handlers/research.py:81] Swallowed exception: %s: %s", type(e).__name__, e)
            orch.speak(f"Error saving file: {str(e)}")
    else:
        # Just display/speak the result
        orch.speak(summary)
        orch.ctx.update(last_response=summary, query=query, last_search=query, current_topic=query)

    return True


_PRICE_WORDS = re.compile(r"\b(?:price|prices|prise|cost|costs|cheap|cheapest|under\s+\d|below\s+\d|budget|compare|comparison|vs|versus|deal|deals|offer|offers|rs|inr)\b|[₹$]", re.I)


def is_price_query(query: str) -> bool:
    """Shopping questions get a short, price-only answer from the results, not a 300-word encyclopedia entry."""
    return bool(_PRICE_WORDS.search(query or ""))


def _parse_research_query(c):
    """Extract research query and save location from command."""
    cmd = c.lower().strip()
    query = None
    save_path = None

    # Pattern: "research X and save to Y"
    save_patterns = [
        r"and\s+save\s+(?:the\s+)?(?:result|output|content|information|answer)?\s*(?:to|in|into)\s+(?:the\s+)?(.+?)(?:\s*$)",
        r"save\s+(?:the\s+)?(?:result|output|content|information|answer)?\s*(?:to|in|into)\s+(?:the\s+)?(.+?)(?:\s*$)",
        r"export\s+(?:the\s+)?(?:result|output|answer)?\s*(?:to|as)\s+(?:the\s+)?(.+?)(?:\s*$)",
    ]

    for pattern in save_patterns:
        match = re.search(pattern, cmd, re.IGNORECASE)
        if match:
            save_path = match.group(1).strip()
            # Remove the save part from the command to get the query
            query = re.split(pattern, cmd, flags=re.IGNORECASE)[0].strip()
            break

    if not query:
        # Remove research prefixes
        query = re.sub(r"^(research|look up|find out|google|search the web for|search online for|search the internet for)\s+", "", cmd, flags=re.IGNORECASE)

    # Clean up common prefixes
    query = re.sub(r"^(about|on|for)\s+", "", query, flags=re.IGNORECASE)

    return query, save_path


def _web_search(query):
    """Titles and snippets of real pages, or "" when the search gave nothing."""
    from core.connectors_notes.websearch import search
    return "\n\n".join(f"{r['title']}\n{r['snippet']}" for r in search(query, 5) if r.get("snippet"))


def _generate_filename(query):
    """Generate a filename from the research query."""
    # Clean the query to make a valid filename
    clean = re.sub(r'[^\w\s-]', '', query.lower())
    clean = re.sub(r'[-\s]+', '_', clean)[:50]
    return f"research_{clean}.txt"
