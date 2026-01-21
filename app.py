# app.py
import os
import json
import datetime
import pytz
import streamlit as st
import requests
from dotenv import load_dotenv
from dateutil.parser import parse as dateutil_parse
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build
from google_auth_httplib2 import AuthorizedHttp
import httplib2
from google.auth.exceptions import RefreshError

# -----------------------
# Config / env
# -----------------------
load_dotenv()

URL = os.getenv(
    "BOSCH_AOAI_URL",
    "https://aoai-farm.bosch-temp.com/api/openai/deployments/askbosch-prod-farm-openai-gpt-4o-mini-2024-07-18/chat/completions?api-version=2024-08-01-preview"
)
API_KEY = os.getenv("API_KEY")

SCOPES = ['https://www.googleapis.com/auth/calendar']
INDIA_TZ = pytz.timezone("Asia/Kolkata")

# -----------------------
# Utils
# -----------------------
def extract_json(text: str):
    """Extract the first JSON object from text."""
    if not text or not isinstance(text, str):
        return None
    try:
        return json.loads(text.strip())
    except Exception:
        pass
    start = text.find("{")
    if start == -1:
        return None
    brace = 0
    for i in range(start, len(text)):
        if text[i] == "{":
            brace += 1
        elif text[i] == "}":
            brace -= 1
            if brace == 0:
                try:
                    return json.loads(text[start:i+1])
                except Exception:
                    return None
    return None

def normalize_datetime(dt_input):
    if not dt_input:
        return None
    try:
        dt = dateutil_parse(str(dt_input), fuzzy=True)
    except Exception:
        return None
    if dt.tzinfo is None:
        dt = INDIA_TZ.localize(dt)
    else:
        dt = dt.astimezone(INDIA_TZ)
    return dt.isoformat()

# -----------------------
# Google Calendar service
# -----------------------
def get_calendar_service():
    creds = None
    if os.path.exists("token.json"):
        try:
            # Ensure token.json is valid JSON (catch empty/corrupt files)
            with open("token.json", "r", encoding="utf-8") as f:
                json.load(f)
            creds = Credentials.from_authorized_user_file("token.json", SCOPES)
        except Exception as e:
            # Common cause: empty or corrupted token.json (JSONDecodeError/ValueError)
            st.warning("Local `token.json` appears to be invalid or corrupted. Backing it up to `token.json.bak` and forcing re-auth.")
            try:
                # Try to move to a backup file so user can inspect it if needed
                if os.path.exists("token.json.bak"):
                    os.remove("token.json.bak")
                os.replace("token.json", "token.json.bak")
            except Exception:
                try:
                    os.remove("token.json")
                except Exception:
                    pass
            creds = None

    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:
            try:
                creds.refresh(Request())
            except Exception as e:
                # Handle cases like deleted OAuth client (server returns 'deleted_client')
                msg = str(e)
                if "deleted_client" in msg or isinstance(e, RefreshError):
                    # Remove local token so a fresh auth flow is triggered
                    if os.path.exists("token.json"):
                        try:
                            os.remove("token.json")
                        except Exception:
                            pass
                    st.warning(
                        "Stored token is invalid (deleted OAuth client). Removed local token.json — please re-download `credentials.json` from Google Cloud Console if needed and re-run to re-authorize."
                    )
                    creds = None
                else:
                    raise
        else:
            try:
                flow = InstalledAppFlow.from_client_secrets_file("credentials.json", SCOPES)
                creds = flow.run_local_server(port=8080)
            except FileNotFoundError:
                st.error("Missing `credentials.json`. Download your OAuth client JSON from Google Cloud Console and place it at `credentials.json`.")
                raise
        # If refresh failed earlier and we removed the token (creds is None),
        # trigger a fresh auth flow so we don't attempt to call to_json() on None.
        if not creds:
            try:
                flow = InstalledAppFlow.from_client_secrets_file("credentials.json", SCOPES)
                creds = flow.run_local_server(port=8080)
            except FileNotFoundError:
                st.error("Missing `credentials.json`. Download your OAuth client JSON from Google Cloud Console and place it at `credentials.json`.")
                raise
        with open("token.json", "w") as token:
            token.write(creds.to_json())
        st.success("✅ Token created and saved.")

    http = httplib2.Http()
    authed_http = AuthorizedHttp(creds, http=http)
    return build("calendar", "v3", http=authed_http)

# -----------------------
# Calendar functions
# -----------------------
def view_events(service):
    st.subheader("📅 Upcoming Events")
    start = (datetime.datetime.now(INDIA_TZ) - datetime.timedelta(days=1)).isoformat()
    end = (datetime.datetime.now(INDIA_TZ) + datetime.timedelta(days=30)).isoformat()
    try:
        events = service.events().list(
            calendarId="primary",
            timeMin=start,
            timeMax=end,
            maxResults=50,
            singleEvents=True,
            orderBy="startTime"
        ).execute().get("items", [])
    except Exception as e:
        st.error(f"Failed to fetch events: {e}")
        return

    if not events:
        st.info("No upcoming events found.")
    else:
        for e in events:
            start_time = e["start"].get("dateTime", e["start"].get("date"))
            summary = e.get("summary", "(No Title)")
            link = e.get("htmlLink", "")
            if link:
                st.markdown(f"**{summary}** - {start_time} [📎 Open in Calendar]({link})")
            else:
                st.write(f"**{summary}** - {start_time}")

def schedule_event(service, event_data=None):
    if event_data is None:
        st.subheader("📝 Schedule a Meeting")
        title = st.text_input("Event Title")
        description = st.text_area("Description")
        start_date = st.date_input("Start Date")
        start_time = st.time_input("Start Time")
        end_date = st.date_input("End Date")
        end_time = st.time_input("End Time")
        attendees_input = st.text_input("Attendees (comma-separated emails)")

        if not st.button("Create Event"):
            return

        event_data = {
            "title": title,
            "description": description,
            "attendees": [{"email": e.strip()} for e in attendees_input.split(",") if e.strip()],
            "start_datetime": INDIA_TZ.localize(datetime.datetime.combine(start_date, start_time)).isoformat(),
            "end_datetime": INDIA_TZ.localize(datetime.datetime.combine(end_date, end_time)).isoformat()
        }

    # Conflict check
    conflicts = service.events().list(
        calendarId="primary",
        timeMin=event_data["start_datetime"],
        timeMax=event_data["end_datetime"],
        singleEvents=True,
        orderBy="startTime"
    ).execute().get("items", [])
    if conflicts:
        st.error("⚠️ Conflict! You already have events in this time slot:")
        for ev in conflicts:
            st.write(f"- {ev.get('summary','(No Title)')} at {ev['start'].get('dateTime', ev['start'].get('date'))}")
        return

    # Create event
    event_body = {
        "summary": event_data["title"],
        "description": event_data["description"],
        "start": {"dateTime": event_data["start_datetime"], "timeZone": "Asia/Kolkata"},
        "end": {"dateTime": event_data["end_datetime"], "timeZone": "Asia/Kolkata"},
        "attendees": event_data["attendees"],
        "conferenceData": {
            "createRequest": {
                "requestId": f"{int(datetime.datetime.now().timestamp())}",
                "conferenceSolutionKey": {"type": "hangoutsMeet"}
            }
        },
        "reminders": {"useDefault": True},
    }
    try:
        created = service.events().insert(
            calendarId="primary",
            body=event_body,
            conferenceDataVersion=1,
            sendUpdates="all"
        ).execute()
    except Exception as e:
        st.error(f"Failed to create event: {e}")
        return

    link = created.get("htmlLink", "")
    meet = created.get("conferenceData", {}).get("entryPoints", [{}])[0].get("uri", "")
    st.success(f"✅ Event created: [Open in Calendar]({link})")
    if meet:
        st.markdown(f"🔗 **Google Meet Link:** [Join Meeting]({meet})")
    attendees = created.get("attendees", [])
    if attendees:
        st.subheader("📧 Invitations sent to:")
        for a in attendees:
            st.write(f"- {a['email']} (status: {a['responseStatus']})")

def delete_event(service, event_data=None):
    st.subheader("🗑 Delete an Event")
    start = (datetime.datetime.now(INDIA_TZ) - datetime.timedelta(days=1)).isoformat()
    end = (datetime.datetime.now(INDIA_TZ) + datetime.timedelta(days=30)).isoformat()
    events = service.events().list(
        calendarId="primary",
        timeMin=start,
        timeMax=end,
        maxResults=50,
        singleEvents=True,
        orderBy="startTime"
    ).execute().get("items", [])
    if not events:
        st.info("No events to delete.")
        return
    mapping = {f"{e.get('summary','(No Title)')} ({e['start'].get('dateTime', e['start'].get('date'))})": e["id"] for e in events}
    choice = st.selectbox("Select event to delete", list(mapping.keys()))
    if st.button("Delete Event"):
        try:
            service.events().delete(calendarId="primary", eventId=mapping[choice], sendUpdates="all").execute()
            st.success(f"✅ Event '{choice}' deleted.")
            st.rerun()
        except Exception as e:
            st.error(f"Failed to delete: {e}")

# -----------------------
# LLM
# -----------------------
def ask_llm(user_input):
    now = datetime.datetime.now(INDIA_TZ).strftime("%Y-%m-%d %H:%M:%S %Z")
    prompt = f"""
    You are an AI assistant for Google Calendar.
    Current IST: {now}
    User: {user_input}

    Resolve relative times (tomorrow, next Monday, 2h later) into ISO datetimes (Asia/Kolkata).
    Return only valid JSON:
    {{
      "action": "schedule_event" | "view_events" | "delete_event",
      "title": "...",
      "description": "...",
      "attendees": ["email1", "email2"],
      "start_datetime": "YYYY-MM-DDTHH:MM:SS",
      "end_datetime": "YYYY-MM-DDTHH:MM:SS",
      "event_id": "... if delete ..."
    }}
    """
    headers = {
        "Content-Type": "application/json",
        "genaiplatform-farm-subscription-key": API_KEY
    }
    payload = {"messages": [{"role": "user", "content": prompt}], "max_tokens": 500}
    try:
        resp = requests.post(URL, headers=headers, json=payload, timeout=30)
        resp.raise_for_status()
        return resp.json()["choices"][0]["message"]["content"]
    except Exception as e:
        return json.dumps({"error": str(e)})

def ai_agent(service):
    st.subheader("🤖 AI Assistant")
    msg = st.chat_input("Ask me to schedule/view/delete a meeting...")
    if not msg:
        return
    st.write(f"🗣️ You: {msg}")
    raw = ask_llm(msg)
    parsed = extract_json(raw)
    if not parsed:
        st.error("❌ Could not parse LLM output")
        st.code(raw)
        return
    st.json(parsed)
    action = parsed.get("action")
    if action == "schedule_event":
        parsed["start_datetime"] = normalize_datetime(parsed.get("start_datetime"))
        parsed["end_datetime"] = normalize_datetime(parsed.get("end_datetime"))
        parsed["attendees"] = [{"email": a.strip()} if isinstance(a, str) else a for a in parsed.get("attendees", [])]
        schedule_event(service, parsed)
    elif action == "view_events":
        view_events(service)
    elif action == "delete_event":
        delete_event(service, parsed)
    else:
        st.warning("⚠️ Unknown action from LLM")

# -----------------------
# Main
# -----------------------
def main():
    st.title("📅 Meeting Scheduler + AI Agent")
    menu = ["AI Assistant", "View Events", "Schedule Event", "Delete Event"]
    choice = st.sidebar.radio("Choose Action", menu)
    try:
        service = get_calendar_service()
    except Exception as e:
        st.error(f"Failed to connect to Calendar: {e}")
        return
    if choice == "AI Assistant":
        ai_agent(service)
    elif choice == "View Events":
        view_events(service)
    elif choice == "Schedule Event":
        schedule_event(service)
    elif choice == "Delete Event":
        delete_event(service)

if __name__ == "__main__":
    main()
