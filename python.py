import discord
from discord.ext import tasks
import cloudscraper
import asyncio
import database  # This imports your database.py file
import traceback
from selenium import webdriver
from selenium.webdriver.chrome.options import Options
import time
import os
from dotenv import load_dotenv

# Load environment variables from .env file
load_dotenv()

# --- CREDENTIALS ---
BOT_TOKEN = os.getenv("BOT_TOKEN")
CHANNEL_ID = int(os.getenv("CHANNEL_ID", 1463174280111198336))
UPWORK_AUTH = os.getenv("UPWORK_AUTH")
COOKIES = {
    "visitor_id": os.getenv("VISITOR_ID"),
    "__cf_bm": os.getenv("CF_BM"),
    "UniversalSearchNuxt_vt": os.getenv("UNIVERSAL_SEARCH"),
    "cf_clearance": os.getenv("CF_CLEARANCE")
}
HEADERS = {
    "Authorization": UPWORK_AUTH,
    "Content-Type": "application/json",
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "en-US,en;q=0.9",
    "X-Upstream-Params": "...", # Find this value in your browser Network tab
    "Origin": "https://www.upwork.com",
    "Referer": "https://www.upwork.com/nx/search/jobs/",
    "Sec-Fetch-Dest": "empty",
    "Sec-Fetch-Mode": "cors",
    "Sec-Fetch-Site": "same-origin"
}

# --- THE DETAILS FETCHER ---
def fetch_exact_details(job_id, scraper):
    """
    Fetch detailed job information. Since the GraphQL 'job' field may not exist,
    we'll return a placeholder with basic details from search results.
    In production, you'd need to find the correct GraphQL alias or scrape HTML.
    """
    details_url = "https://www.upwork.com/api/graphql/v1?alias=visitorJobDetails"
    
    payload = {
        "alias": "visitorJobDetails",
        "query": """query visitorJobDetails($id: ID!) {
            jobPubDetails(id: $id) {
                opening {
                    description
                    budget {
                        amount
                        currencyCode
                    }
                }
            }
        }""",
        "variables": {
            "id": job_id
        }
    }
    
    try:
        resp = scraper.post(details_url, headers=HEADERS, cookies=COOKIES, json=payload, timeout=10)
        data = resp.json()
        
        if 'errors' in data:
            error_msg = data['errors'][0].get('message', 'Unknown error') if data['errors'] else 'Unknown error'
            # Skip jobs with access restrictions
            if 'restricted' in error_msg.lower() or 'access' in error_msg.lower():
                return None  # Signal to skip this job
            print(f"GraphQL Error for {job_id}: {error_msg}")
            return {}  # Return empty dict for other errors
            
        return data.get('data', {}).get('jobPubDetails', {}).get('opening') or {}
        
    except Exception as e:
        print(f"fetch_exact_details error for {job_id}: {e}")
        return {}
# --- DISCORD BOT LOGIC ---
intents = discord.Intents.default()
intents.message_content = True
client = discord.Client(intents=intents)

@tasks.loop(seconds=60)
async def monitor_upwork():
    scraper = cloudscraper.create_scraper()
    search_url = "https://www.upwork.com/api/graphql/v1?alias=visitorJobSearch"
    search_payload = {
        "query": "query VisitorJobSearch($requestVariables: VisitorJobSearchV1Request!) { search { universalSearchNuxt { visitorJobSearchV1(request: $requestVariables) { results { id title } } } } }",
        "variables": {"requestVariables": {"userQuery": "python", "paging": {"offset": 0, "count": 10}}}
    }
    
    try:
        response = scraper.post(search_url, headers=HEADERS, json=search_payload, timeout=10)
    except Exception as e:
        print(f"monitor_upwork: search request failed: {e}")
        return

    if response.status_code != 200:
        print(f"monitor_upwork: search non-200 status {response.status_code}")
        return

    try:
        data = response.json()
    except ValueError:
        print("monitor_upwork: invalid JSON from search")
        return

    jobs = data.get('data', {}).get('search', {}).get('universalSearchNuxt', {}).get('visitorJobSearchV1', {}).get('results', []) or []
    channel = client.get_channel(CHANNEL_ID)

    try:
        for job in jobs:
            job_id = job.get('id')
            if not job_id:
                continue

            # Call function from database.py
            if database.is_new_job(job_id):
                exact_data = fetch_exact_details(job_id, scraper)
                if exact_data is None:
                    # Skip restricted/inaccessible jobs
                    database.mark_seen(job_id)
                    continue
                
                # exact_data is now a dict (possibly empty) instead of None
                title = job.get('title') or exact_data.get('title') or '(no title)'
                msg = await channel.send(f"🚀 **New Job Found:** {title}")
                thread = await msg.create_thread(name=f"Details-{job_id[:8]}")

                amount_data = exact_data.get('amount') or exact_data.get('budget')
                if isinstance(amount_data, dict):
                    amt = amount_data.get('amount')
                    curr = amount_data.get('currencyCode') or amount_data.get('currency')
                    if amt is not None or curr:
                        budget_str = f"{amt or ''} {curr or ''}".strip()
                    else:
                        budget_str = "Not specified"
                else:
                    budget_str = str(amount_data) if amount_data else "Not specified"

                description = exact_data.get('description') or '(no description available)'
                # Truncate description to fit within Discord's 2000 char limit
                # Reserve ~200 chars for budget info and formatting
                max_desc_len = 1750
                if len(description) > max_desc_len:
                    description = description[:max_desc_len].rsplit(' ', 1)[0] + '...'
                
                message_content = f"**Budget:** {budget_str}\n**Description:**\n{description}"
                try:
                    await thread.send(message_content)
                except Exception as e:
                    print(f"Failed to send thread message for {job_id}: {e}")

                # Save job to database.py
                database.mark_seen(job_id)
                await asyncio.sleep(2)
    except Exception as e:
        print(f"Error processing jobs: {e}")
        traceback.print_exc()
    
@client.event
async def on_ready():
    database.init_db() # Call initialization from database.py
    print(f'Bot {client.user} is monitoring Upwork...')
    monitor_upwork.start()

client.run(BOT_TOKEN)
def refresh_upwork_auth():
    options = Options()
    options.add_argument("--headless") # Runs without a visible window [cite: 583]
    options.add_argument("--disable-gpu")
    options.add_argument("user-agent=Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36") 
    
    driver = webdriver.Chrome(options=options)
    try:
        driver.get("https://www.upwork.com/nx/search/jobs/")
        time.sleep(5) # Allow page and scripts to load [cite: 296]

        # 1. Extract the Bearer Token from LocalStorage [cite: 550, 568]
        token = driver.execute_script("return localStorage.getItem('oauth2_global_js_token');")
        
        # 2. Extract All Cookies [cite: 548, 560]
        selenium_cookies = driver.get_cookies()
        cookies_dict = {c['name']: c['value'] for c in selenium_cookies}
        
        # 3. Extract the x-upstream-params from a performance entry (Advanced)
        # Often these are needed for GraphQL consistency
        
        print("Successfully refreshed tokens via Browser Automation.")
        return token, cookies_dict
    finally:
        driver.quit()