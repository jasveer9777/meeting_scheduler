from __future__ import print_function
import os
import datetime
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build
from google_auth_httplib2 import AuthorizedHttp
import httplib2

# Google Calendar API scope
SCOPES = ['https://www.googleapis.com/auth/calendar']

# CNTLM proxy configuration
PROXY_HOST = "127.0.0.1"
PROXY_PORT = 3128  # default CNTLM port

def authenticate_google_calendar():
    """Authenticate with Google Calendar and return the service object."""
    creds = None
    if os.path.exists('token.json'):
        creds = Credentials.from_authorized_user_file('token.json', SCOPES)

    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:
            creds.refresh(Request())
        else:
            flow = InstalledAppFlow.from_client_secrets_file('credentials.json', SCOPES)
            creds = flow.run_local_server(port=8080)

        with open('token.json', 'w') as token:
            token.write(creds.to_json())
        print("✅ Token saved at: token.json")

    # Use CNTLM proxy
    proxy_info = httplib2.ProxyInfo(
        proxy_type=httplib2.socks.PROXY_TYPE_HTTP,
        proxy_host=PROXY_HOST,
        proxy_port=PROXY_PORT,
    )

    http = httplib2.Http(proxy_info=proxy_info)
    authed_http = AuthorizedHttp(creds, http=http)

    return build('calendar', 'v3', http=authed_http)

def show_upcoming_events(service):
    """Fetch and display upcoming 5 events."""
    now = datetime.datetime.now(datetime.timezone.utc).isoformat()
    print("📅 Getting the upcoming 5 events...")
    events_result = service.events().list(
        calendarId='primary', timeMin=now,
        maxResults=5, singleEvents=True,
        orderBy='startTime'
    ).execute()

    events = events_result.get('items', [])

    if not events:
        print("No upcoming events found.")
    for event in events:
        start = event['start'].get('dateTime', event['start'].get('date'))
        print(f"{start} - {event.get('summary', '(No Title)')}")

def create_event(service):
    """Ask user for event details and create a Google Calendar event."""
    title = input("Enter event title: ").strip()
    description = input("Enter event description: ").strip()
    date_str = input("Enter event date (YYYY-MM-DD): ").strip()
    start_time_str = input("Enter start time (HH:MM, 24h format): ").strip()
    end_time_str = input("Enter end time (HH:MM, 24h format): ").strip()
    attendees_str = input("Enter attendee emails (comma separated): ").strip()

    try:
        date = datetime.datetime.strptime(date_str, "%Y-%m-%d").date()
        start_time = datetime.datetime.strptime(start_time_str, "%H:%M").time()
        end_time = datetime.datetime.strptime(end_time_str, "%H:%M").time()
    except ValueError:
        print("❌ Invalid date/time format. Please try again.")
        return

    start_datetime = datetime.datetime.combine(date, start_time, tzinfo=datetime.timezone.utc)
    end_datetime = datetime.datetime.combine(date, end_time, tzinfo=datetime.timezone.utc)

    attendees = [{"email": email.strip()} for email in attendees_str.split(",") if email.strip()]

    # Check for conflicts
    print("🔍 Checking for conflicts...")
    conflicts = service.events().list(
        calendarId='primary',
        timeMin=start_datetime.isoformat(),
        timeMax=end_datetime.isoformat(),
        singleEvents=True,
        orderBy='startTime'
    ).execute()

    if conflicts.get("items"):
        print("⚠️ Conflict! You already have an event in this time slot:")
        for event in conflicts["items"]:
            print(f"- {event['summary']} ({event['start'].get('dateTime', event['start'].get('date'))})")
        return

    # Create event
    event = {
        'summary': title,
        'description': description,
        'start': {'dateTime': start_datetime.isoformat(), 'timeZone': 'Asia/Kolkata'},
        'end': {'dateTime': end_datetime.isoformat(), 'timeZone': 'Asia/Kolkata'},
        'attendees': attendees,
        'reminders': {
            'useDefault': False,
            'overrides': [
                {'method': 'email', 'minutes': 24*60},
                {'method': 'popup', 'minutes': 10},
            ],
        },
    }

    created_event = service.events().insert(calendarId='primary', body=event).execute()
    print(f"✅ Event created: {created_event.get('htmlLink')}")

def main():
    service = authenticate_google_calendar()
    while True:
        print("\n--- Meeting Scheduler ---")
        print("1. Show upcoming events")
        print("2. Create a new event")
        print("3. Exit")
        choice = input("Choose an option: ").strip()

        if choice == "1":
            show_upcoming_events(service)
        elif choice == "2":
            create_event(service)
        elif choice == "3":
            print("👋 Goodbye!")
            break
        else:
            print("❌ Invalid choice, please try again.")

if __name__ == "__main__":
    main()
