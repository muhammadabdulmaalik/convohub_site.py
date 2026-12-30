"""
Convohub board - a small website (Python + Flask) to show and sell chatboards.

Run:
    pip install flask
    Put your Gemini API key in gemini_api_key.txt (same folder as this file).
    python convohub_upgradesite.py
Optional files in the same folder (never share them or put them on GitHub):
    admin_password.txt   password for the /admin page
    email_password.txt   Gmail "App password", to get an email for every new order
Then open http://127.0.0.1:5000 in your browser.
Orders sent from the website are saved in orders.csv next to this file.
"""
import csv
import hmac
import json
import os
import queue
import re
import secrets
import smtplib
import threading
import time
import urllib.request
from datetime import datetime
from email.message import EmailMessage

from flask import Flask, Response, abort, jsonify, redirect, render_template, request, session, url_for
from jinja2 import DictLoader
from dotenv import load_dotenv

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
load_dotenv(os.path.join(BASE_DIR, ".env"), encoding="utf-8-sig", override=True)

# ---- Change these to your own details -------------------------------------
OWNER_NAME = "Muhammad Abdul Maalik"
SITE_NAME = "Convohub board"
CONTACT_EMAIL = "muhammadabdulmaalik12@gmail.com"
CURRENCY = "USD"
WHATSAPP_NUMBER = "923284635957"  # WhatsApp link on the Order page; use "" to hide it
GOOGLE_VERIFY = ""    # Google Search Console: paste only the content="..." code here
AI_PER_MINUTE = 5     # AI questions one visitor can ask per minute
AI_PER_DAY = 100      # AI questions for the whole website per 24 hours
AI_WAIT_SECONDS = 8   # longest wait for Gemini, then a ready-made answer is shown
GEMINI_MODEL = "gemini-3.5-flash-lite"   # change if Google AI Studio shows a different model ID

PRODUCTS = [
    {"id": "starter", "name": "Starter Board", "price": 50,
     "desc": "A simple chatboard for one website. Answers common questions."},
    {"id": "business", "name": "Business Board", "price": 150,
     "desc": "Custom replies, your branding, and a chat history page."},
    {"id": "custom", "name": "Custom AI Board", "price": 300,
     "desc": "Connected to an AI API key, built around your business."},
]
# ----------------------------------------------------------------------------


# ---- The four chatbot pages: edit the text as you like ----------------------
BOTS = {
    "custom-ai": {
        "name": "Custom AI Chatbot", "icon": "\u25c6",
        "seo_title": "Custom AI Chatbot for Your Business",
        "seo_desc": "A chatbot built around your products and tone, with replies in English or Roman Urdu.",
        "short": "A chatbot built around your own business, products and style.",
        "about": "Every business is different. A custom AI chatbot is planned around your products, "
                 "your common customer questions and the tone you want. It connects to an AI model "
                 "through an API key, so it can answer questions written in many different ways.",
        "features": ["Answers based on your business details", "Your name, colors and greeting",
                     "Can reply in English or Roman Urdu", "Ready-made backup answers"],
        "best": "Shops and brands that want their own style of chatbot.",
        "demo": ("What do you sell?", "I can tell you about our products. What are you looking for?"),
    },
    "automated": {
        "name": "AI Automated Chatbot", "icon": "\u21bb",
        "seo_title": "Automated FAQ Chatbot for Websites",
        "seo_desc": "Answer repeated questions about price, delivery and ordering automatically.",
        "short": "Handles repeated questions automatically, at any hour your website is online.",
        "about": "Many customers ask the same things: price, timing, delivery and how to order. "
                 "An automated chatbot replies to these on its own, so you spend less time typing "
                 "the same answers again and again.",
        "features": ["Instant replies to common questions", "Quick-question buttons",
                     "Guides customers to your order form", "Passes difficult questions to your email"],
        "best": "Busy businesses that get the same messages every day.",
        "demo": ("How do I order?", "Open the order page, fill in the form, and we will contact you."),
    },
    "lead-generation": {
        "name": "AI Lead Generation Chatbot", "icon": "\u25ce",
        "seo_title": "Lead Generation Chatbot for Websites",
        "seo_desc": "Ask visitors what they need and collect their details, so you can follow up.",
        "short": "Helps turn website visitors into possible customers.",
        "about": "A lead generation chatbot talks to visitors, asks what they need and encourages "
                 "interested people to leave their details, so you can follow up with them. "
                 "The questions and the way details are saved are set up for your business.",
        "features": ["Asks visitors what they need", "Collects details only when the visitor chooses to share them",
                     "Suggests a suitable product or service", "Setup planned around your sales steps"],
        "best": "Service providers, academies and sellers looking for new customers.",
        "demo": ("I want to learn more.", "Sure! What kind of service are you looking for?"),
    },
    "customer-support": {
        "name": "AI Customer Support Chatbot", "icon": "\u2726",
        "seo_title": "Customer Support Chatbot",
        "seo_desc": "Give customers first help with delivery, returns and common problems on your website.",
        "short": "Gives customers first help with their questions and problems.",
        "about": "A support chatbot answers help questions using the information you provide, such as "
                 "delivery, returns and basic troubleshooting. When it cannot help, it shows the "
                 "customer how to contact you.",
        "features": ["Help with common problems", "Explains your delivery and return rules",
                     "Clear and polite replies", "Shows your contact email when needed"],
        "best": "Online stores and businesses with after-sale questions.",
        "demo": ("I have a problem with my order.", "Sorry about that. Please tell me what happened."),
    },
}
# ----------------------------------------------------------------------------


# ---- Chatbot: edit these questions and answers as you like ------------------
def price_list():
    return ", ".join(f"{p['name']} ({CURRENCY} {p['price']:,})" for p in PRODUCTS)

# Each rule: (words to look for in the customer's message, answer)
FAQ = [
    (["hello", "hi", "salam", "assalam", "hey"],
     f"Hello! Welcome to {SITE_NAME}. Ask me about prices, ordering, delivery, support, or about {OWNER_NAME}."),
    (["about", "yourself", "introduce", "introduction", "bio", "founder"],
     f"{OWNER_NAME} is a computer science student who builds chatboards with Python. "
     "He speaks English, Urdu and Punjabi, teaches computer science lectures, and wants to become an AI developer."),
    (["study", "studied", "education", "degree", "qualification", "adp", "padhai", "parha", "parhai", "university", "college", "student"],
     f"{OWNER_NAME} is studying for a BS in Computer Science (BSCS). His studies are ongoing, "
     "and he also teaches computer science lectures."),
    (["skill", "skills", "python", "html", "flask", "programming", "coding"],
     f"{OWNER_NAME}'s skills: HTML, CSS, Python, C++, C#, Flask, Git, GitHub, AI Chatbot, Chatbot Integration, AI Automation, SEO Audit, SEO Strategy, SEO Keyword Research, AI SEO, Meta Pixel, GeoAPI. This website and chatboard are built with Python (Flask), HTML, CSS and JavaScript."),
    (["experience", "job", "career", "daraz", "dispatcher", "teach", "teacher", "lecture", "lectures", "background", "worked"],
     f"{OWNER_NAME} has worked as a seller on Daraz and as a truck dispatcher at a call center. "
     "He now teaches computer science lectures and builds chatboards."),
    (["language", "languages", "urdu", "punjabi", "english", "zuban", "bolte"],
     f"{OWNER_NAME} speaks English, Urdu and Punjabi. You can chat here in English or Roman Urdu."),
    (["become", "goal", "future", "dream", "developer"],
     f"{OWNER_NAME} wants to become an AI developer, and he is building towards that with Python and chatboards."),
    (["price", "cost", "kitne", "kitna", "rate", "charges", "plan"],
     lambda: "Our chatboards: " + price_list() + ". You can order from the Order page."),
    (["order", "buy", "purchase", "kharid", "lena"],
     "To order, open the Order page, choose a chatbot type and package, fill in the form and press Send order. "
     f"{OWNER_NAME} will contact you to confirm."),
    (["pay", "payment", "jazzcash", "easypaisa", "bank"],
     f"Payment details are shared by {OWNER_NAME} after your order is confirmed."),
    (["time", "delivery", "how long", "kitna time", "deliver", "ready"],
     "A Starter Board is usually ready in a few days. Bigger boards take longer. We confirm the time when you order."),
    (["custom", "api", "ai", "own"],
     "The Custom AI Board is built around your business and connected to an AI API key. Tell us what you need in the order form."),
    (["support", "help", "problem", "issue", "error", "not working", "masla"],
     f"Sorry about the problem! Please write what happened and email {CONTACT_EMAIL}. "
     f"{OWNER_NAME} will fix it."),
    (["refund", "return", "wapis"],
     f"For refunds or changes please contact {OWNER_NAME} at {CONTACT_EMAIL}."),
    (["who", "owner", "made", "creator"],
     f"{SITE_NAME} is made by {OWNER_NAME}, a computer science student and Python developer. "
     "Ask me about his studies, skills or experience."),
    (["contact", "email", "phone", "number", "whatsapp"],
     f"You can email {CONTACT_EMAIL}, or send the order form and we will contact you."),
    (["thanks", "thank", "shukria", "bye"],
     "You are welcome! Come back any time."),
]


def matches(word, text, tokens):
    if " " in word:                      # phrase: look anywhere in the text
        return word in text
    if len(word) <= 3:                   # short word: must match exactly (e.g. "ai", "hi")
        return word in tokens
    return any(t.startswith(word) for t in tokens)   # longer word: also matches "prices", "orders"


def bot_reply(message):
    text = message.lower()
    tokens = re.findall(r"[a-z0-9']+", text)
    for words, answer in FAQ:
        if any(matches(w, text, tokens) for w in words):
            return answer() if callable(answer) else answer
    return ("I am not sure about that. Please ask about prices, ordering, delivery or support, "
            f"or email {CONTACT_EMAIL} and {OWNER_NAME} will help you.")
# -----------------------------------------------------------------------------


# ---- Gemini AI (the key stays on the server, never in the web page) ---------
def load_key():
    key = os.getenv("API_KEY", "")
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "gemini_api_key.txt")
    if not key and os.path.exists(path):
        with open(path, encoding="utf-8-sig") as f:
            key = f.read()
    return key.strip()


def system_prompt():
    return (
        f"You are the assistant on the {SITE_NAME} website, made by {OWNER_NAME}. "
        "Reply briefly, in English or Roman Urdu to match the customer. "
        f"About him: he is studying BSCS (ongoing); skills: HTML, CSS, Python, C++, C#, Flask, Git, GitHub, AI Chatbot, Chatbot Integration, AI Automation, SEO Audit, SEO Strategy, SEO Keyword Research, AI SEO, Meta Pixel, GeoAPI; has worked as a Daraz seller "
        "and a call center truck dispatcher; teaches computer science lectures; speaks English, Urdu "
        "and Punjabi; wants to become an AI developer. "
        f"Chatbot types: " + ", ".join(b["name"] for b in BOTS.values()) + ". "
        f"Packages: {price_list()}. Customers order using the Order page; "
        "payment details are shared after the order is confirmed. "
        f"The only contact detail you may give is {CONTACT_EMAIL}. Never give a phone number. "
        "Do not invent facts, discounts or promises. If you do not know, suggest emailing."
    )


def call_gemini(request_data, result):
    try:
        with urllib.request.urlopen(request_data, timeout=AI_WAIT_SECONDS) as response:
            result.put((json.load(response)["choices"][0]["message"]["content"], None))
    except Exception as error:
        result.put((None, error))


def ai_reply(message, history=()):
    key = load_key()
    if not key:
        return bot_reply(message)
    request_data = urllib.request.Request(
        "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions",
        data=json.dumps({"model": GEMINI_MODEL, "messages": [
            {"role": "system", "content": system_prompt()},
            *history,
            {"role": "user", "content": message},
        ]}).encode("utf-8"),
        headers={"Authorization": "Bearer " + key, "Content-Type": "application/json"},
    )
    result = queue.Queue()
    threading.Thread(target=call_gemini, args=(request_data, result), daemon=True).start()
    try:
        text, error = result.get(timeout=AI_WAIT_SECONDS)   # strict time limit
    except queue.Empty:
        text, error = None, f"no answer within {AI_WAIT_SECONDS} seconds"
    if text:
        return text
    print("Gemini error:", error or "empty answer")
    return fallback_reply(message)


def fallback_reply(message):
    reply = bot_reply(message)
    if reply.startswith("I am not sure"):
        return ("Sorry, our AI assistant is busy right now. Please try again in a little while, "
                f"or email {CONTACT_EMAIL}.")
    return reply
# -----------------------------------------------------------------------------

app = Flask(__name__)
ORDERS_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "orders.csv")

BASE_PAGE = """
<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{% block title %}{{ site }}{% endblock %}</title>
<meta name="description" content="{% block description %}{% endblock %}">
<link rel="canonical" href="{{ request.base_url.replace('http://', 'https://') }}">
{% if google_verify %}<meta name="google-site-verification" content="{{ google_verify }}">{% endif %}
<link rel="preconnect" href="https://fonts.googleapis.com">
<link href="https://fonts.googleapis.com/css2?family=Bricolage+Grotesque:wght@500;700;800&family=Instrument+Sans:wght@400;500;600&display=swap" rel="stylesheet">
<style>
  :root{
    --paper:#070707; --ink:#F7F3F2; --muted:#B5ABAB; --accent:#FF6B6B; --gold:#F2C078;
    --accent-ink:#140606; --mint:#221A1A; --line:#332626; --card:#131010;
  }
  *{box-sizing:border-box}
  html{scroll-behavior:smooth}
  body{margin:0;background:var(--paper);color:var(--ink);
       font:17px/1.6 "Instrument Sans",system-ui,sans-serif}
  h1,h2,h3{font-family:"Bricolage Grotesque","Instrument Sans",sans-serif;line-height:1.1;margin:0}
  a{color:inherit}
  :focus-visible{outline:3px solid var(--accent);outline-offset:3px}
  .wrap{max-width:1050px;margin:0 auto;padding:0 22px}
  header{display:flex;justify-content:space-between;align-items:center;padding:22px 0}
  .logo{font:800 22px "Bricolage Grotesque",sans-serif;text-decoration:none}
  nav a{margin-left:22px;text-decoration:none;color:var(--muted);font-weight:500}
  nav a:hover{color:var(--ink)}
  .hero{display:grid;grid-template-columns:1.1fr .9fr;gap:40px;align-items:center;padding:50px 0 70px}
  .hero h1{font-size:clamp(38px,6vw,64px);font-weight:800;letter-spacing:-.02em}
  .hero p{color:var(--muted);max-width:46ch;margin:20px 0 28px}
  .btn{display:inline-block;background:var(--accent);color:var(--accent-ink);border:0;
       padding:13px 24px;border-radius:10px;font:600 16px "Instrument Sans",sans-serif;
       text-decoration:none;cursor:pointer}
  .btn:hover{background:#FF8A8A}
  .btn.ghost{background:transparent;color:var(--ink);border:1.5px solid var(--line);margin-left:8px}
  .btn.ghost:hover{border-color:var(--ink);background:transparent}
  /* the memorable thing: a live-looking chat board */
  .board{background:var(--card);border:1px solid var(--line);border-radius:18px;
         box-shadow:0 20px 50px rgba(255,107,107,.10);overflow:hidden;max-width:440px}
  .board-top{background:var(--accent);color:var(--accent-ink);padding:12px 18px;font-weight:600;
             display:flex;justify-content:space-between}
  .msgs{padding:18px;display:flex;flex-direction:column;gap:12px;min-height:250px}
  .b{max-width:82%;padding:10px 14px;border-radius:14px;font-size:15px;line-height:1.45}
  .b.bot{background:var(--mint);align-self:flex-start;border-bottom-left-radius:4px}
  .b.me{background:var(--accent);color:var(--accent-ink);align-self:flex-end;border-bottom-right-radius:4px}
  .typing{align-self:flex-start;color:var(--muted);font-size:14px}
  section{padding:56px 0}
  h2{font-size:clamp(28px,4vw,40px);font-weight:700;margin-bottom:10px}
  .sub{color:var(--muted);margin:0 0 30px;max-width:56ch}
  .plans{display:grid;grid-template-columns:repeat(auto-fit,minmax(260px,1fr));gap:20px}
  .plan{background:var(--card);border:1px solid var(--line);border-radius:14px;padding:26px;
        display:flex;flex-direction:column}
  .plan.pick{border:2px solid var(--accent)}
  .plan h3{font-size:22px}
  .price{font:700 30px "Bricolage Grotesque",sans-serif;margin:12px 0 6px}
  .plan p{color:var(--muted);flex:1;margin:0 0 20px}
  form.order{background:var(--card);border:1px solid var(--line);border-radius:14px;
             padding:28px;max-width:560px}
  label{display:block;font-weight:600;margin:14px 0 6px}
  input,select,textarea{width:100%;padding:11px 12px;border:1.5px solid var(--line);
        border-radius:9px;font:inherit;background:#0D0A0A;color:var(--ink)}
  input:focus,select:focus,textarea:focus{border-color:var(--accent);outline:none}
  .ok{background:var(--mint);padding:14px 18px;border-radius:10px;margin-bottom:22px;font-weight:500}
  footer{border-top:1px solid var(--line);padding:30px 0 40px;color:var(--muted);
         display:flex;justify-content:space-between;flex-wrap:wrap;gap:10px}
  footer strong{color:var(--ink)}
  .eyebrow{display:inline-block;color:var(--accent);font-weight:600;letter-spacing:.04em;
           text-transform:uppercase;font-size:13px;margin-bottom:14px}
  .photo{position:relative;justify-self:center;width:100%;max-width:460px}
  .photo img{display:block;width:100%;aspect-ratio:1/1;object-fit:cover;object-position:50% 20%;
             border-radius:24px;border:1px solid var(--line);box-shadow:0 24px 70px rgba(255,107,107,.18)}
  .tag{position:absolute;left:16px;right:16px;bottom:16px;padding:14px 18px;border-radius:14px;
       background:rgba(10,7,7,.82);backdrop-filter:blur(8px);border:1px solid var(--line)}
  .tag strong{display:block;font:700 19px "Bricolage Grotesque",sans-serif}
  .tag span{color:var(--muted);font-size:14px}
  nav{display:flex;flex-wrap:wrap;gap:6px 20px;justify-content:flex-end}
  nav a{margin:0;font-size:15px}
  nav a.on{color:var(--ink)}
  header{gap:16px;flex-wrap:wrap}
  .center{text-align:center}
  .center .sub{margin-left:auto;margin-right:auto}
  .board{margin:0 auto;text-align:left}
  .plans.two{grid-template-columns:repeat(auto-fit,minmax(min(100%,420px),1fr))}
  a.plan{text-decoration:none;transition:border-color .2s,transform .2s}
  a.plan:hover{border-color:var(--accent);transform:translateY(-4px)}
  .icon{width:46px;height:46px;border-radius:14px;background:var(--accent);color:#140606;display:grid;
        place-items:center;font-size:24px;margin-bottom:18px}
  .more{font-weight:600}
  ul.features{list-style:none;padding:0;margin:0;display:grid;gap:12px;
              grid-template-columns:repeat(auto-fit,minmax(250px,1fr))}
  ul.features li{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:16px 18px}
  form.order{margin:0 auto}
  .page-head{padding:50px 0 10px}
  .page-head h1{font-size:clamp(34px,5vw,54px)}
  .page-head p{color:var(--muted);max-width:60ch;margin:18px auto 28px}
  /* chatbot: opens in the middle of the screen */
  #chat-open{position:fixed;left:50%;transform:translateX(-50%);bottom:18px;z-index:20;border-radius:40px;
             white-space:nowrap;box-shadow:0 8px 30px rgba(255,107,107,.35)}
  #shade{position:fixed;inset:0;z-index:30;background:rgba(0,0,0,.7);backdrop-filter:blur(6px);
         display:none;align-items:center;justify-content:center;padding:16px}
  #shade.open{display:flex}
  #chat{width:100%;max-width:520px;max-height:100%;display:flex;flex-direction:column;overflow:hidden;
        background:rgba(19,16,16,.97);border:1px solid rgba(255,107,107,.35);border-radius:26px;
        box-shadow:0 0 80px rgba(255,107,107,.15)}
  #chat-head{display:flex;align-items:center;gap:12px;padding:16px 18px;border-bottom:1px solid var(--line)}
  #chat-head .orb{width:40px;height:40px;border-radius:50%;flex:none;
        background:radial-gradient(circle at 32% 28%,#ffd9d9,#FF6B6B 45%,#3a1515)}
  #chat-head strong{display:block;line-height:1.2}
  #chat-head small{color:var(--muted)}
  #chat-close{margin-left:auto;background:none;border:0;color:var(--ink);font-size:28px;cursor:pointer;line-height:1}
  #chat-log{height:360px;min-height:90px;flex:0 1 auto;overflow-y:auto;padding:18px;display:flex;
            flex-direction:column;gap:12px;scrollbar-width:thin;scrollbar-color:#4a3434 transparent}
  #chat-log .b{white-space:pre-wrap;overflow-wrap:anywhere;flex:none}
  #chat-form{display:flex;gap:8px;margin:4px 14px 14px;padding:6px;border:1px solid var(--line);
             border-radius:40px;background:#0D0A0A}
  #chat-form input{flex:1;min-width:0;border:0;background:transparent;border-radius:40px;padding-left:14px}
  #chat-form .btn{border-radius:40px;padding:10px 20px}
  .quick{display:flex;flex-wrap:wrap;gap:8px;justify-content:center;padding:6px 14px 10px}
  .quick button{background:transparent;color:var(--ink);border:1px solid #4a3434;border-radius:20px;
                padding:6px 14px;font:500 13px "Instrument Sans",sans-serif;cursor:pointer}
  .quick button:hover{background:var(--accent);color:#140606}
  footer{padding-bottom:100px}
  .text{max-width:720px;margin:0 auto}
  .text h2{font-size:26px;margin:32px 0 10px}
  .text p,.text li{color:var(--muted)}
  details{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:14px 18px;margin-bottom:10px}
  summary{cursor:pointer;font-weight:600}
  details p{color:var(--muted);margin:10px 0 0}
  .board .quick{padding-bottom:16px}
  @media(max-width:800px){.hero{grid-template-columns:1fr}nav a{margin-left:14px}}
  @media(prefers-reduced-motion:no-preference){
    .typing{animation:pulse 1.4s ease-in-out infinite}
    @keyframes pulse{50%{opacity:.35}}
  }
  .price,.tag span,.more{color:var(--gold)}
  .logo,nav a.on{color:var(--accent)}
  .text a,.sub a{color:var(--accent)}
  .hero h1,.page-head h1{background:linear-gradient(90deg,#F7F3F2 55%,#FF8A8A);-webkit-background-clip:text;background-clip:text;color:transparent}
  /* chatbot stays white */
  #chat-open,#shade{--accent:#FFFFFF;--accent-ink:#08090C;--mint:#1A1E28;--line:#252A37;--muted:#9BA3B7}
  #chat-open{box-shadow:0 8px 30px rgba(255,255,255,.25)}
  #chat{background:rgba(18,21,28,.97);border-color:rgba(255,255,255,.22);box-shadow:0 0 80px rgba(255,255,255,.10)}
  #chat-head .orb{background:radial-gradient(circle at 32% 28%,#fff,#aab2c5 45%,#2b303d)}
  #chat-form{background:#0C0F14}
  #chat .quick button{border-color:#3a4050}
  #chat .quick button:hover{background:#fff;color:#08090C}
  #chat .btn:hover,#chat-open:hover{background:#DDE1EA}
  ul.chips{list-style:none;padding:0;margin:0;display:flex;flex-wrap:wrap;justify-content:center;gap:10px}
  ul.chips li{background:var(--card);border:1px solid var(--line);border-radius:30px;padding:9px 18px;font-weight:500}
  .wa{display:inline-block;background:#25D366;color:#062b14;font-weight:600;padding:12px 18px;border-radius:30px;text-decoration:none}
  #menu{display:none;background:none;border:1px solid var(--line);border-radius:10px;color:var(--ink);font-size:22px;padding:4px 12px;cursor:pointer}
  @media(max-width:800px){.js #menu{display:block}.js nav{display:none;width:100%;flex-direction:column;gap:12px;background:var(--card);border:1px solid var(--line);border-radius:14px;padding:16px}.js nav.open{display:flex}}
  .reveal{opacity:0;transform:translateY(24px);transition:opacity .6s,transform .6s}
  .reveal.show{opacity:1;transform:none}
</style>
<script>document.documentElement.classList.add("js")</script>
</head>
<body>
<div class="wrap">
  <header>
    <a class="logo" href="{{ url_for('home') }}">{{ site }}</a>
    <button id="menu" type="button" aria-label="Menu" aria-expanded="false">&#9776;</button>
    <nav>
      <a href="{{ url_for('home') }}" class="{{ 'on' if request.endpoint == 'home' }}">Home</a>
      {% for slug, b in bots.items() %}
      <a href="{{ url_for('bot_page', slug=slug) }}" class="{{ 'on' if request.view_args.get('slug') == slug }}">{{ b.name.replace(' Chatbot','') }}</a>
      {% endfor %}
      <a href="{{ url_for('demos') }}" class="{{ 'on' if request.endpoint == 'demos' }}">Demos</a>
      <a href="{{ url_for('builder') }}" class="{{ 'on' if request.endpoint == 'builder' }}">Build a Bot</a>
      <a href="{{ url_for('guides') }}" class="{{ 'on' if request.endpoint in ('guides', 'guide') }}">Guides</a>
      <a href="{{ url_for('order') }}" class="{{ 'on' if request.endpoint == 'order' }}">Order</a>
      <a href="{{ url_for('about') }}" class="{{ 'on' if request.endpoint == 'about' }}">About Me</a>
    </nav>
  </header>
{% block content %}{% endblock %}
  <footer>
    <span>&copy; {{ year }} {{ site }} &middot; <a href="mailto:{{ email }}">{{ email }}</a> &middot; <a href="{{ url_for('privacy') }}">Privacy</a></span>
    <span>Created by <strong>{{ owner }}</strong></span>
  </footer>
</div>

<button class="btn" id="chat-open" type="button">&#10022; Ask {{ site }}</button>
<div id="shade">
  <div id="chat" role="dialog" aria-modal="true" aria-label="Customer help chat">
    <div id="chat-head"><span class="orb"></span><div><strong>{{ site }} assistant</strong><small>Ask about our chatbots</small></div>
      <button id="chat-close" type="button" aria-label="Close chat">&times;</button></div>
    <div id="chat-log" aria-live="polite"></div>
    <div class="quick">
      <button type="button">Prices</button><button type="button">How to order</button>
      <button type="button">Delivery time</button><button type="button">Support</button>
    </div>
    <form id="chat-form" autocomplete="off">
      <input id="chat-input" placeholder="Type your question" aria-label="Your question" maxlength="500" required>
      <button class="btn" type="submit">Send</button>
    </form>
  </div>
</div>
<script>
  const past = [];
  const box = document.getElementById("shade"), log = document.getElementById("chat-log"),
        openBtn = document.getElementById("chat-open"), input = document.getElementById("chat-input");
  function add(text, who){
    const d = document.createElement("div");
    d.className = "b " + who; d.textContent = text;
    log.appendChild(d); log.scrollTop = log.scrollHeight; return d;
  }
  async function ask(text){
    add(text, "me");
    const wait = add("Typing...", "bot");
    try{
      const r = await fetch("{{ url_for('chat') }}", {method:"POST", signal:AbortSignal.timeout({{ wait * 1000 + 4000 }}),
        headers:{"Content-Type":"application/json"}, body:JSON.stringify({message:text, history:past.slice(-6)})});
      wait.textContent = (await r.json()).reply;
      past.push({role:"user", content:text}, {role:"assistant", content:wait.textContent});
    }catch(e){ wait.textContent = "Sorry, I could not connect. Please try again."; }
  }
  openBtn.onclick = () => { box.classList.add("open"); input.focus();
    if(!log.children.length) add("Hello! I am the {{ site }} assistant. How can I help you today?", "bot"); };
  document.getElementById("chat-close").onclick = () => { box.classList.remove("open"); openBtn.focus(); };
  document.getElementById("chat-form").onsubmit = e => { e.preventDefault();
    const t = input.value.trim(); if(t){ input.value=""; ask(t); } };
  document.querySelectorAll("#chat .quick button").forEach(b => b.onclick = () => ask(b.textContent));
  const close = document.getElementById("chat-close");
  box.onclick = e => { if(e.target === box) close.click(); };
  document.addEventListener("keydown", e => { if(e.key === "Escape" && box.classList.contains("open")) close.click(); });
  document.querySelectorAll("[data-chat]").forEach(b => b.onclick = () => openBtn.onclick());
  const menu = document.getElementById("menu"), nav = document.querySelector("nav");
  menu.onclick = () => menu.setAttribute("aria-expanded", nav.classList.toggle("open"));
  if("IntersectionObserver" in window && !matchMedia("(prefers-reduced-motion: reduce)").matches){
    const seen = new IntersectionObserver(list => list.forEach(e => { if(e.isIntersecting){ e.target.classList.add("show"); seen.unobserve(e.target);
      setTimeout(() => e.target.classList.remove("reveal", "show"), 700); } }));
    document.querySelectorAll("section .plan, section h2, ul.features li").forEach(el => { el.classList.add("reveal"); seen.observe(el); });
  }
</script>
</body>
</html>
"""

HOME_PAGE = """
{% extends "base" %}
{% block title %}Website Chatbots in Pakistan | {{ site }}{% endblock %}
{% block description %}AI and automated chatbots for shops and businesses in Pakistan. Answer customers and collect leads. Packages from {{ cur }} {{ "{:,}".format(products[0].price) }}.{% endblock %}
{% block content %}
  <div class="hero">
    <div>
      <span class="eyebrow">Chatbots by {{ owner }}</span>
      <h1>Chatbots that talk to your customers.</h1>
      <p>{{ site }} builds AI chatbots for shops and businesses. Choose the type you need, send your order, and I will set it up for you.</p>
      <a class="btn" href="#types">See chatbots</a>
      <button class="btn ghost" type="button" data-chat>Try our assistant</button>
    </div>
    <div class="photo">
      <img src="{{ photo }}" alt="{{ owner }}">
      <div class="tag"><strong>{{ owner }}</strong><span>Founder &amp; Python Developer, {{ site }}</span></div>
    </div>
  </div>
  <section id="types" class="center">
    <h2>Choose your chatbot</h2>
    <p class="sub">Four types. Open any one to read its full details.</p>
    <div class="plans two">
      {% for slug, b in bots.items() %}
      <a class="plan" href="{{ url_for('bot_page', slug=slug) }}">
        <h3>{{ b.name }}</h3><p style="margin-top:12px">{{ b.short }}</p><span class="more">View details &rarr;</span>
      </a>
      {% endfor %}
    </div>
  </section>
  <section class="center">
    <h2>Packages</h2>
    <p class="sub">Prices are in {{ cur }}.</p>
    <div class="plans">
      {% for p in products %}
      <div class="plan {{ 'pick' if p.id == 'business' }}">
        <h3>{{ p.name }}</h3><div class="price">{{ cur }} {{ "{:,}".format(p.price) }}</div><p>{{ p.desc }}</p>
        <a class="btn" href="{{ url_for('order', package=p.id) }}">Order {{ p.name }}</a>
      </div>
      {% endfor %}
    </div>
  </section>
  <section class="center">
    <h2>About</h2>
    <p class="sub">{{ site }} is made by {{ owner }}, a computer science student and Python developer. Questions? Write to <a href="mailto:{{ email }}">{{ email }}</a>.</p>
    <a class="btn" href="{{ url_for('about') }}">More about me</a>
  </section>
{% endblock %}
"""

BOT_PAGE = """
{% extends "base" %}
{% block title %}{{ bot.seo_title }} | {{ site }}{% endblock %}
{% block description %}{{ bot.seo_desc }}{% endblock %}
{% block content %}
  <div class="page-head center">
    <h1>{{ bot.name }}</h1>
    <p>{{ bot.about }}</p>
    <a class="btn" href="{{ url_for('order', type=slug) }}">Order this chatbot</a>
    <button class="btn ghost" type="button" data-chat>Ask a question</button>
  </div>
  <section>
    <h2 class="center" style="margin-bottom:26px">What it can include</h2>
    <ul class="features">{% for f in bot.features %}<li>&#10003; {{ f }}</li>{% endfor %}</ul>
  </section>
  <section class="center">
    <h2>Example chat</h2>
    <p class="sub">A sample conversation to show the idea.</p>
    <div class="board">
      <div class="board-top"><span>{{ bot.name }}</span><span>example</span></div>
      <div class="msgs" style="min-height:0"><div class="b me">{{ bot.demo[0] }}</div><div class="b bot">{{ bot.demo[1] }}</div></div>
    </div>
  </section>
  <section class="text">
    <h2>How setup works</h2>
    <ol><li>Send the <a href="{{ url_for('order', type=slug) }}">order form</a> with your chatbot type and package.</li>
    <li>I contact you to confirm the details and the time needed.</li>
    <li>Payment details are shared after your order is confirmed.</li>
    <li>Your chatbot is set up for your business.</li></ol>
    <h2>Price</h2>
    <p>{% for p in products %}{{ p.name }}: {{ cur }} {{ "{:,}".format(p.price) }}{{ "; " if not loop.last else "." }}{% endfor %}</p>
    <h2>Questions and answers</h2>
    {% for q, a in bot.faqs + common_faqs %}<details><summary>{{ q }}</summary><p>{{ a }}</p></details>{% endfor %}
    <p>See it working in the <a href="{{ url_for('demos') }}">demo chatbots</a>.</p>
  </section>
  <section class="center">
    <h2>Best for</h2>
    <p class="sub">{{ bot.best }}</p>
    <a class="btn ghost" href="{{ url_for('home') }}#types">&larr; All chatbots</a>
  </section>
{% endblock %}
"""

ORDER_PAGE = """
{% extends "base" %}
{% block title %}Order a Website Chatbot | {{ site }}{% endblock %}
{% block description %}Choose your chatbot type and package, then send your order. We will contact you to confirm it.{% endblock %}
{% block content %}
  <section>
    <div class="center"><h2>Order a chatbot</h2>
    <p class="sub">Fill in the form and I will contact you to confirm your order.</p>
    {% if done %}<div class="ok" role="status">Order received. {{ owner }} will contact you soon.</div>{% endif %}</div>
    <form class="order" method="post" action="{{ url_for('order') }}">
      <label for="name">Your name</label>
      <input id="name" name="name" required>
      <label for="contact">Email or phone</label>
      <input id="contact" name="contact" required>
      <label for="type">Chatbot type</label>
      <select id="type" name="type">
        {% for slug, b in bots.items() %}
        <option value="{{ slug }}" {{ 'selected' if slug == chosen_type }}>{{ b.name }}</option>
        {% endfor %}
      </select>
      <label for="product">Package</label>
      <select id="product" name="product">
        {% for p in products %}
        <option value="{{ p.id }}" {{ 'selected' if p.id == choose else '' }}>{{ p.name }} - {{ cur }} {{ "{:,}".format(p.price) }}</option>
        {% endfor %}
      </select>
      <label for="notes">What should your chatbot do?</label>
      <textarea id="notes" name="notes" rows="4">{{ notes|e }}</textarea>
      <p style="color:var(--muted);font-size:14px">Your details are saved so I can contact you about this order. Read the <a href="{{ url_for('privacy') }}">privacy page</a>.</p>
      <p><button class="btn" type="submit">Send order</button></p>
      {% if whatsapp %}<p><a class="wa" href="https://wa.me/{{ whatsapp }}" target="_blank" rel="noopener">Chat with us on WhatsApp</a></p>{% endif %}
    </form>
  </section>
{% endblock %}
"""

ABOUT_PAGE = """
{% extends "base" %}
{% block title %}About {{ owner }} | {{ site }}{% endblock %}
{% block description %}{{ owner }} is a BSCS student and Python developer who builds website chatbots at {{ site }}.{% endblock %}
{% block content %}
  <div class="hero">
    <div class="photo">
      <img src="{{ photo }}" alt="{{ owner }}">
    </div>
    <div>
      <span class="eyebrow">About me</span>
      <h1 style="font-size:clamp(34px,5vw,52px)">{{ owner }}</h1>
      <p>I am a BSCS student and the founder of {{ site }}. I teach computer science lectures, work with Python, Flask and web technologies, and my goal is to become an AI developer.</p>
      <a class="btn" href="{{ url_for('home') }}#types">See my chatbots</a>
      <a class="btn ghost" href="mailto:{{ email }}">Email me</a>
    </div>
  </div>
  <section>
    <h2 class="center" style="margin-bottom:26px">My background</h2>
    <div class="plans two">
      <div class="plan"><h3>Education</h3><p style="margin:12px 0 0">BS in Computer Science (BSCS), ongoing.</p></div>
      <div class="plan"><h3>Teaching</h3><p style="margin:12px 0 0">I teach computer science lectures and have 1 year of teaching experience.</p></div>
      <div class="plan"><h3>Work experience</h3><p style="margin:12px 0 0">Seller on Daraz, and truck dispatcher at a call center.</p></div>
      <div class="plan"><h3>Project</h3><p style="margin:12px 0 0">{{ site }}: a website with an AI-connected chat assistant, where customers can send chatbot orders.</p></div>
    </div>
  </section>
  <section class="center">
    <h2 style="margin-bottom:26px">Skills and languages</h2>
    <h3 style="margin-bottom:14px">Skills</h3>
    <ul class="chips"><li>HTML</li><li>CSS</li><li>Python</li><li>C++</li><li>C#</li><li>Flask</li><li>Git</li><li>GitHub</li><li>AI Chatbot</li><li>Chatbot Integration</li><li>AI Automation</li><li>SEO Audit</li><li>SEO Strategy</li><li>SEO Keyword Research</li><li>AI SEO</li><li>Meta Pixel</li><li>GeoAPI</li></ul>
    <h3 style="margin:28px 0 14px">Languages</h3>
    <ul class="chips"><li>English</li><li>Urdu</li><li>Punjabi</li></ul>
  </section>
  <section class="center">
    <h2>My goal</h2>
    <p class="sub">I want to become an AI developer.</p>
    <a class="btn" href="{{ url_for('order') }}">Order a chatbot</a>
  </section>
{% endblock %}
"""

# ---- Questions shown on the chatbot pages ----------------------------------
COMMON_FAQS = [
    ("How long does it take?", "A Starter Board is usually ready in a few days. Bigger boards take longer. The time is confirmed when you order."),
    ("How do I pay?", "Payment details are shared after your order is confirmed."),
    ("What about refunds or changes?", "Please write to " + CONTACT_EMAIL + " before you order or whenever you need a change."),
]
BOT_FAQS = {
    "custom-ai": [
        ("What is a custom AI chatbot?", "A chatbot planned around your products and tone, connected to an AI model through an API key."),
        ("Can it reply in Roman Urdu?", "Yes, it can reply in English or Roman Urdu."),
        ("Are AI usage charges included?", "Please ask by email before you order, because AI services can have their own charges and limits."),
    ],
    "automated": [
        ("What can it answer?", "Repeated questions such as price, timing, delivery and how to order."),
        ("What if it does not know?", "It passes the customer to your email."),
    ],
    "lead-generation": [
        ("What is a lead?", "A visitor who shows interest and chooses to share contact details."),
        ("Are visitors forced to share details?", "No. Details are collected only when the visitor chooses to share them."),
    ],
    "customer-support": [
        ("What does it need from me?", "Your delivery, return and troubleshooting information."),
        ("Does it replace a person?", "No. It gives first help and shows how to contact you when it cannot help."),
    ],
}
for _slug, _faqs in BOT_FAQS.items():
    BOTS[_slug]["faqs"] = _faqs

# ---- Demo chatbots (made-up businesses, ready-made answers, no API use) ----
DEMOS = [
    ("Demo Shop", [("Delivery kitne din mein?", "Is demo dukan ki delivery 3 se 5 din mein hoti hai."),
                   ("Can I return an item?", "In this demo shop, unused items can be returned within 7 days.")]),
    ("Demo Academy", [("Which courses do you teach?", "This demo academy teaches Python and HTML."),
                      ("Class ka time kya hai?", "Demo academy ki class shaam 5 baje hoti hai.")]),
    ("Demo Clinic", [("What are your timings?", "This demo clinic is open 10 am to 6 pm, Monday to Saturday."),
                     ("Appointment kaise milegi?", "Apna naam aur pasand ka din batayein, reception confirm karegi. (Demo)")]),
]

DEMOS_PAGE = """
{% extends "base" %}
{% block title %}Website Chatbot Demos | {{ site }}{% endblock %}
{% block description %}Try sample chatbots for a shop, an academy and a clinic, with questions in English and Roman Urdu.{% endblock %}
{% block content %}
  <style>
    .tabs{display:flex;flex-wrap:wrap;justify-content:center;gap:10px;margin-bottom:22px}
    .tabs button{background:var(--card);color:var(--ink);border:1px solid var(--line);border-radius:30px;
      padding:10px 22px;font:600 15px "Instrument Sans",sans-serif;cursor:pointer}
    .tabs button[aria-pressed="true"]{background:var(--accent);color:#140606}
    .demo{max-width:560px;margin:0 auto;background:var(--card);border:1px solid var(--line);border-radius:22px;overflow:hidden;
      box-shadow:0 30px 80px rgba(0,0,0,.5)}
    .demo[hidden]{display:none}
    .demo-head{display:flex;align-items:center;gap:12px;padding:16px 18px;border-bottom:1px solid var(--line)}
    .demo-head .av{width:42px;height:42px;border-radius:50%;background:var(--accent);color:#140606;display:grid;place-items:center;font-weight:700}
    .demo-head strong{display:block;line-height:1.2}
    .demo-head small{color:#5fd68a}
    .demo .msgs{height:340px;overflow-y:auto}
    .demo .msgs .b{flex:none}
    .demo .quick{border-top:1px solid var(--line);padding:12px 14px 4px}
    .demo form{display:flex;gap:8px;padding:10px 14px 14px}
    .demo form input{flex:1;min-width:0;border-radius:30px;padding-left:16px}
    .demo form .btn{border-radius:30px}
    #chat-open{display:none}
  </style>
  <div class="page-head center"><h1>Try a demo chatbot</h1>
  <p>Pick a business, then tap a question or type your own. These businesses are made up and the answers are ready-made.</p></div>
  <div class="tabs">
    {% for name, qa in demos %}<button type="button" data-tab="{{ loop.index0 }}" aria-pressed="{{ 'true' if loop.first else 'false' }}">{{ name }}</button>{% endfor %}
  </div>
  {% for name, qa in demos %}
  <div class="demo" {{ 'hidden' if not loop.first }}>
    <div class="demo-head"><span class="av">{{ name.split()[-1][0] }}</span><div><strong>{{ name }} assistant</strong><small>&#9679; Demo</small></div></div>
    <div class="msgs" aria-live="polite"><div class="b bot">Assalam o alaikum! Welcome to {{ name }}. How can I help you?</div></div>
    <div class="quick">{% for q, a in qa %}<button type="button" data-a="{{ a }}">{{ q }}</button>{% endfor %}</div>
    <form autocomplete="off"><input aria-label="Your question" placeholder="Type your question" maxlength="200" required><button class="btn" type="submit">Send</button></form>
  </div>
  {% endfor %}
  <section class="center"><h2>Want one like this?</h2><p class="sub">I can set up a chatbot with your own business answers.</p>
  <a class="btn" href="{{ url_for('order') }}">Order a chatbot</a></section>
  <script>
    document.querySelectorAll(".demo").forEach(demo => {
      const log = demo.querySelector(".msgs"), qs = [...demo.querySelectorAll("[data-a]")], field = demo.querySelector("input");
      const add = (text, who) => { const d = document.createElement("div"); d.className = "b " + who; d.textContent = text;
        log.appendChild(d); log.scrollTop = log.scrollHeight; return d; };
      const send = (q, a) => { add(q, "me"); const wait = add("Typing...", "bot");
        setTimeout(() => { wait.textContent = a; log.scrollTop = log.scrollHeight; }, 600); };
      qs.forEach(b => b.onclick = () => send(b.textContent, b.dataset.a));
      demo.querySelector("form").onsubmit = e => { e.preventDefault();
        const text = field.value.trim(); if(!text) return; field.value = "";
        const words = t => t.toLowerCase().match(/[a-z]{4,}/g) || [], mine = words(text);
        const hit = qs.find(b => words(b.textContent).some(w => mine.includes(w)));
        send(text, hit ? hit.dataset.a : "This demo only knows the sample questions. A real chatbot would be set up with your business answers."); };
    });
    const tabs = document.querySelectorAll("[data-tab]");
    tabs.forEach(t => t.onclick = () => {
      tabs.forEach(x => x.setAttribute("aria-pressed", x === t));
      document.querySelectorAll(".demo").forEach((d, i) => d.hidden = i != t.dataset.tab);
    });
  </script>
{% endblock %}
"""

GUIDES = {
    "website-chatbot-price-pakistan": {
        "title": "Website Chatbot Price in Pakistan",
        "desc": "What affects the price of a website chatbot, the Convohub board packages in USD, and what to ask before ordering.",
        "body": """<p>The price of a website chatbot depends mostly on how much it has to do.</p>
<h2>What changes the price</h2>
<ul><li>Ready-made answers are simpler than AI answers.</li><li>Your own branding and custom replies take extra work.</li><li>Connecting an AI model can bring separate usage charges from the AI provider.</li></ul>
<h2>Our packages</h2>
<p>{% for p in products %}<strong>{{ p.name }}</strong>, {{ cur }} {{ "{:,}".format(p.price) }}: {{ p.desc }}<br>{% endfor %}</p>
<h2>Ask before you order</h2>
<ul><li>How long will it take?</li><li>Are there monthly charges?</li><li>Who changes the answers later?</li><li>Where are customer details saved?</li></ul>""",
    },
    "chatbot-for-online-shop": {
        "title": "How a Chatbot Helps an Online Shop",
        "desc": "The questions a chatbot can answer for an online shop, how to prepare them, and where a person is still needed.",
        "body": """<p>Online shops often get the same questions about price, delivery and returns. A chatbot can give the first answer.</p>
<h2>Good jobs for a chatbot</h2>
<ul><li>Sharing prices and delivery rules.</li><li>Explaining how to order.</li><li>Asking what the customer is looking for.</li></ul>
<h2>Prepare your answers</h2>
<ol><li>Write down the ten questions customers ask you most.</li><li>Write a short, true answer for each one.</li><li>Decide which problems should go to you directly.</li><li>Test the chatbot with your own messages before customers use it.</li></ol>
<h2>Where a person is still needed</h2>
<p>Complaints, payment problems and unusual requests should reach a person.</p>""",
    },
}

GUIDES_PAGE = """
{% extends "base" %}
{% block title %}Chatbot Guides | {{ site }}{% endblock %}
{% block description %}Short guides about website chatbots for shops and businesses in Pakistan.{% endblock %}
{% block content %}
  <section class="text"><h1>Chatbot guides</h1>
  {% for slug, g in guides.items() %}<h2><a href="{{ url_for('guide', slug=slug) }}">{{ g.title }}</a></h2><p>{{ g.desc }}</p>{% endfor %}
  </section>
{% endblock %}
"""

GUIDE_PAGE = """
{% extends "base" %}
{% block title %}{{ g.title }} | {{ site }}{% endblock %}
{% block description %}{{ g.desc }}{% endblock %}
{% block content %}
  <article class="text"><section><h1>{{ g.title }}</h1><p>By {{ owner }}</p>{{ body|safe }}
  <p><a href="{{ url_for('demos') }}">Try the demos</a> or <a href="{{ url_for('order') }}">order a chatbot</a>.</p></section></article>
{% endblock %}
"""

PRIVACY_PAGE = """
{% extends "base" %}
{% block title %}Privacy | {{ site }}{% endblock %}
{% block description %}What {{ site }} saves when you use the order form or the chat assistant.{% endblock %}
{% block content %}
  <section class="text"><h1>Privacy</h1>
  <h2>Order form</h2><p>Your name, email or phone, chatbot type, package, notes and the time of the order are saved so that I can contact you about it. A copy may be sent to my email through Gmail.</p>
  <h2>Chat assistant</h2><p>Questions you type may be sent to Google's Gemini service to create a reply. Please do not type passwords, card numbers or other private details. Recent messages in the open chat are sent with your question so the reply makes sense. This website's code does not save your chat messages.</p>
  <h2>Technical data</h2><p>Your IP address is used briefly to limit how many messages can be sent. The hosting company may keep its own server logs. Fonts are loaded from Google Fonts.</p>
  <h2>Deleting your details</h2><p>Write to <a href="mailto:{{ email }}">{{ email }}</a> to ask for your order details to be deleted.</p>
  </section>
{% endblock %}
"""

# ---- Private files and settings --------------------------------------------
HERE = os.path.dirname(os.path.abspath(__file__))
STATUS_FILE = os.path.join(HERE, "order_status.json")
STATUSES = ["New", "In progress", "Completed", "Cancelled"]


def read_secret(env_name, file_name):
    value = os.getenv(env_name, "")
    path = os.path.join(HERE, file_name)
    if not value and os.path.exists(path):
        with open(path, encoding="utf-8-sig") as f:
            value = f.read()
    return value.strip()


def session_key():
    path = os.path.join(HERE, "secret_key.txt")
    if not os.path.exists(path):
        with open(path, "w", encoding="utf-8") as f:
            f.write(secrets.token_hex(32))
    return read_secret("SECRET_KEY", "secret_key.txt")


app.secret_key = session_key()
app.config.update(SESSION_COOKIE_SAMESITE="Lax", SESSION_COOKIE_SECURE=bool(os.getenv("PYTHONANYWHERE_DOMAIN")))


# ---- 1. Email for every new order ------------------------------------------
def send_order_email(row):
    password = read_secret("EMAIL_PASSWORD", "email_password.txt").replace(" ", "")
    if not password:
        return
    mail = EmailMessage()
    mail["Subject"] = f"New order - {SITE_NAME}"
    mail["From"] = mail["To"] = CONTACT_EMAIL
    labels = ["Time", "Name", "Contact", "Package", "Notes", "Chatbot type"]
    mail.set_content("\n".join(f"{k}: {v}" for k, v in zip(labels, row)))
    try:   # the order is already saved, so an email problem must not break the page
        with smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=10) as server:
            server.login(CONTACT_EMAIL, password)
            server.send_message(mail)
    except Exception as error:
        print("Order email failed:", error)


# ---- 2. Admin panel ---------------------------------------------------------
login_fails = []   # times of wrong passwords in the last 15 minutes


def load_orders():
    if not os.path.exists(ORDERS_FILE):
        return []
    with open(ORDERS_FILE, newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    saved = {}
    if os.path.exists(STATUS_FILE):
        with open(STATUS_FILE, encoding="utf-8") as f:
            saved = json.load(f)
    for number, row in enumerate(rows):
        row["id"] = str(number)
        row["status"] = saved.get(str(number), "New")
    return rows


def csrf_token():
    session.setdefault("csrf", secrets.token_hex(16))
    return session["csrf"]


def check_csrf():
    if not hmac.compare_digest(request.form.get("csrf", "").encode(), session.get("csrf", "?").encode()):
        abort(400)


@app.route("/admin", methods=["GET", "POST"])
def admin():
    password = read_secret("ADMIN_PASSWORD", "admin_password.txt")
    error = ""
    if request.method == "POST":
        check_csrf()
        now = time.time()
        login_fails[:] = [t for t in login_fails if now - t < 900]
        if len(login_fails) >= 5:
            error = "Too many wrong tries. Wait 15 minutes."
        elif password and hmac.compare_digest(request.form.get("password", "").encode(), password.encode()):
            session["admin"] = True
            return redirect(url_for("admin"))
        else:
            login_fails.append(now)
            error = "Wrong password."
    logged_in = bool(password) and session.get("admin") is True
    orders = load_orders() if logged_in else []
    return render_template("admin.html", logged_in=logged_in, has_password=bool(password), error=error,
                           orders=orders[::-1], statuses=STATUSES, csrf=csrf_token(),
                           counts={x: sum(o["status"] == x for o in orders) for x in STATUSES})


@app.route("/admin/status", methods=["POST"])
def admin_status():
    if session.get("admin") is not True:
        abort(403)
    check_csrf()
    number, status = request.form.get("id", ""), request.form.get("status", "")
    if status in STATUSES and number in {o["id"] for o in load_orders()}:
        saved = {o["id"]: o["status"] for o in load_orders()}
        saved[number] = status
        with open(STATUS_FILE, "w", encoding="utf-8") as f:
            json.dump(saved, f)
    return redirect(url_for("admin"))


@app.route("/admin/logout", methods=["POST"])
def admin_logout():
    check_csrf()
    session.clear()
    return redirect(url_for("admin"))


# ---- 5. Visitor builds a demo chatbot (runs only in the visitor's browser) --
@app.route("/builder")
def builder():
    return render_template("builder")


ADMIN_PAGE = """
{% extends "base" %}
{% block title %}Admin | {{ site }}{% endblock %}
{% block content %}
<meta name="robots" content="noindex,nofollow">
<section>
{% if not logged_in %}
  <form class="order" method="post"><h2>Admin login</h2>
    {% if not has_password %}<p>Create a file named admin_password.txt next to the website file, write a strong password in it, then reload.</p>{% endif %}
    {% if error %}<div class="ok" role="alert">{{ error }}</div>{% endif %}
    <input type="hidden" name="csrf" value="{{ csrf }}">
    <label for="password">Password</label><input id="password" name="password" type="password" required>
    <p><button class="btn" type="submit">Log in</button></p></form>
{% else %}
  <h2 class="center">Orders</h2>
  <p class="sub center">{% for k, v in counts.items() %}{{ k }}: <strong>{{ v }}</strong>{{ " | " if not loop.last }}{% endfor %}</p>
  {% for o in orders %}
  <div class="plan" style="margin-bottom:14px">
    <h3>{{ o.name }}</h3>
    <p style="margin:10px 0">{{ o.contact }}<br>{{ o.chatbot_type }} &middot; {{ o['product'] }}<br>{{ o.time }}<br>{{ o.notes }}</p>
    <form method="post" action="{{ url_for('admin_status') }}" style="display:flex;gap:8px">
      <input type="hidden" name="csrf" value="{{ csrf }}"><input type="hidden" name="id" value="{{ o.id }}">
      <select name="status" aria-label="Status">{% for x in statuses %}<option {{ 'selected' if x == o.status }}>{{ x }}</option>{% endfor %}</select>
      <button class="btn" type="submit">Save</button></form>
  </div>
  {% else %}<p class="center">No orders yet.</p>{% endfor %}
  <form class="center" method="post" action="{{ url_for('admin_logout') }}"><input type="hidden" name="csrf" value="{{ csrf }}"><button class="btn ghost">Log out</button></form>
{% endif %}
</section>
{% endblock %}
"""

BUILDER_PAGE = """
{% extends "base" %}
{% block title %}Build Your Demo Chatbot | {{ site }}{% endblock %}
{% block description %}Write your business name and common questions, and try your own demo chatbot in seconds.{% endblock %}
{% block content %}
<style>#chat-open{display:none}.row{margin-bottom:14px}.row input{margin-bottom:6px}#preview{margin-top:26px;max-width:560px}#preview[hidden]{display:none}</style>
<div class="page-head center"><h1>Build your demo chatbot</h1><p>Write your business name and up to five questions with answers. Nothing is saved or sent while you test.</p></div>
<section>
  <form class="order" id="make">
    <label for="biz">Business name</label><input id="biz" maxlength="40" required>
    <label>Questions and answers</label>
    {% for n in range(5) %}<div class="row"><input class="q" maxlength="80" placeholder="Question {{ n + 1 }}" aria-label="Question {{ n + 1 }}" {{ 'required' if n == 0 }}><input class="a" maxlength="200" placeholder="Answer {{ n + 1 }}" aria-label="Answer {{ n + 1 }}" {{ 'required' if n == 0 }}></div>{% endfor %}
    <p><button class="btn" type="submit">Create my chatbot</button></p>
  </form>
  <div class="board" id="preview" hidden>
    <div class="board-top"><span id="title"></span><span>demo</span></div>
    <div class="msgs" id="talk" style="max-height:340px;overflow-y:auto" aria-live="polite"></div>
    <div class="quick" id="chips"></div>
    <form id="ask" style="display:flex;gap:8px;padding:12px"><input id="typed" maxlength="200" placeholder="Type your question" aria-label="Your question" required><button class="btn">Send</button></form>
    <p class="center"><a class="btn" id="want">Order this chatbot</a></p>
  </div>
</section>
<script>
(() => {
  const $ = id => document.getElementById(id), words = t => t.toLowerCase().match(/[a-z0-9]{3,}/g) || [];
  let pairs = [];
  const add = (text, who) => { const d = document.createElement("div"); d.className = "b " + who; d.textContent = text;
    $("talk").appendChild(d); $("talk").scrollTop = $("talk").scrollHeight; };
  const answer = text => { add(text, "me"); const mine = words(text); let best = null, score = 0;
    pairs.forEach(p => { const n = words(p[0]).filter(w => mine.includes(w)).length; if(p[0] === text){ best = p; score = 99; } else if(n > score){ best = p; score = n; } });
    add(best ? best[1] : "I do not know that yet. Please contact us.", "bot"); };
  $("make").onsubmit = e => { e.preventDefault();
    const a = document.querySelectorAll(".a");
    pairs = [...document.querySelectorAll(".q")].map((q, i) => [q.value.trim(), a[i].value.trim()]).filter(p => p[0] && p[1]);
    const name = $("biz").value.trim(); if(!name || !pairs.length) return;
    $("title").textContent = name + " assistant"; $("talk").textContent = ""; $("chips").textContent = "";
    add("Hello! Welcome to " + name + ". How can I help you?", "bot");
    pairs.forEach(p => { const b = document.createElement("button"); b.type = "button"; b.textContent = p[0]; b.onclick = () => answer(p[0]); $("chips").appendChild(b); });
    $("want").href = "{{ url_for('order') }}?notes=" + encodeURIComponent(("Business: " + name + "\\n" + pairs.map(p => p[0] + " - " + p[1]).join("\\n")).slice(0, 1500));
    $("preview").hidden = false; $("preview").scrollIntoView({behavior:"smooth"}); };
  $("ask").onsubmit = e => { e.preventDefault(); const t = $("typed").value.trim(); if(t){ $("typed").value = ""; answer(t); } };
})();
</script>
{% endblock %}
"""

app.jinja_loader = DictLoader({"admin.html": ADMIN_PAGE, "builder": BUILDER_PAGE, "demos": DEMOS_PAGE, "guides": GUIDES_PAGE, "guide": GUIDE_PAGE, "privacy": PRIVACY_PAGE, "about": ABOUT_PAGE, "base": BASE_PAGE, "home": HOME_PAGE, "bot": BOT_PAGE, "order": ORDER_PAGE})


@app.context_processor
def shared():
    return dict(site=SITE_NAME, owner=OWNER_NAME, email=CONTACT_EMAIL, cur=CURRENCY,
                products=PRODUCTS, bots=BOTS, common_faqs=COMMON_FAQS, google_verify=GOOGLE_VERIFY, whatsapp=re.sub(r"\D", "", WHATSAPP_NUMBER), wait=AI_WAIT_SECONDS, year=datetime.now().year)


@app.route("/")
def home():
    return render_template("home", photo=PHOTO)


@app.route("/about")
def about():
    return render_template("about", photo=PHOTO)


@app.route("/chatbots/<slug>")
def bot_page(slug):
    if slug not in BOTS:
        abort(404)
    return render_template("bot", slug=slug, bot=BOTS[slug])


@app.route("/demos")
def demos():
    return render_template("demos", demos=DEMOS)


@app.route("/guides")
def guides():
    return render_template("guides", guides=GUIDES)


@app.route("/guides/<slug>")
def guide(slug):
    if slug not in GUIDES:
        abort(404)
    g = GUIDES[slug]
    body = app.jinja_env.from_string(g["body"]).render(products=PRODUCTS, cur=CURRENCY)
    return render_template("guide", g=g, body=body)


@app.route("/privacy")
def privacy():
    return render_template("privacy")


def site_url(endpoint, **values):
    return url_for(endpoint, _external=True, _scheme="https", **values)


@app.route("/robots.txt")
def robots():
    return Response(f"User-agent: *\nDisallow: /chat$\nDisallow: /chat?\nDisallow: /admin\nSitemap: {site_url('sitemap')}\n",
                    mimetype="text/plain")


@app.route("/sitemap.xml")
def sitemap():
    urls = [site_url(n) for n in ("home", "about", "order", "builder", "demos", "guides", "privacy")]
    urls += [site_url("bot_page", slug=s) for s in BOTS]
    urls += [site_url("guide", slug=s) for s in GUIDES]
    xml = ('<?xml version="1.0" encoding="UTF-8"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
           + "".join(f"<url><loc>{u}</loc></url>" for u in urls) + "</urlset>")
    return Response(xml, mimetype="application/xml")


# ---- Request limit (counts reset when the website is reloaded) -------------
visitor_hits = {}   # visitor address -> times of recent AI questions
day_hits = []       # times of all AI questions in the last 24 hours
limit_lock = threading.Lock()


def limit_message(visitor):
    now = time.time()
    with limit_lock:
        day_hits[:] = [t for t in day_hits if now - t < 86400]
        for key in list(visitor_hits):
            visitor_hits[key] = [t for t in visitor_hits[key] if now - t < 60]
            if not visitor_hits[key]:
                del visitor_hits[key]
        if len(visitor_hits.get(visitor, [])) >= AI_PER_MINUTE:
            return "You are sending messages too quickly. Please wait one minute and try again."
        if len(day_hits) >= AI_PER_DAY:
            return f"Our AI assistant has reached its limit for now. Please email {CONTACT_EMAIL}."
        visitor_hits.setdefault(visitor, []).append(now)
        day_hits.append(now)
    return ""


@app.route("/chat", methods=["POST"])
def chat():
    data = request.get_json(silent=True)
    data = data if isinstance(data, dict) else {}
    message = data.get("message", "")
    message = str(message)[:500]
    if message in ("Prices", "How to order", "Delivery time", "Support"):  # buttons: instant answer
        return jsonify(reply=bot_reply(message))
    # PythonAnywhere puts the visitor's real address in X-Real-IP
    visitor = request.headers.get("X-Real-IP") or request.remote_addr or "unknown"
    blocked = limit_message(visitor)
    if blocked:
        return jsonify(reply=blocked)
    past = data.get("history")
    history = [{"role": h["role"], "content": str(h.get("content", ""))[:500]}
               for h in (past if isinstance(past, list) else [])[-6:]
               if isinstance(h, dict) and h.get("role") in ("user", "assistant")]
    return jsonify(reply=ai_reply(message, history))


@app.route("/order", methods=["GET", "POST"])
def order():
    if request.method == "GET":
        return render_template("order", choose=request.args.get("package", ""),
                               chosen_type=request.args.get("type", ""),
                               done=request.args.get("done") == "1",
                               notes=request.args.get("notes", "")[:1500])
    row = [
        datetime.now().isoformat(timespec="seconds"),
        request.form.get("name", "").strip(),
        request.form.get("contact", "").strip(),
        request.form.get("product", ""),
        request.form.get("notes", "").strip(),
        BOTS.get(request.form.get("type", ""), {}).get("name", ""),
    ]
    # stop spreadsheet programs from running a visitor's text as a formula
    row = ["'" + v if v.startswith(("=", "+", "-", "@")) else v for v in (x[:2000] for x in row)]
    new_file = not os.path.exists(ORDERS_FILE)
    with open(ORDERS_FILE, "a", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        if new_file:
            w.writerow(["time", "name", "contact", "product", "notes", "chatbot_type"])
        w.writerow(row)
    send_order_email(row)
    return redirect(url_for("order", done=1))


# ---- Your photo (already inside this file, no extra folder needed) ----------
PHOTO = "data:image/jpeg;base64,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"
# -----------------------------------------------------------------------------


if __name__ == "__main__":
    app.run(debug=False)