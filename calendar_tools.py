from google_auth_oauthlib.flow import InstalledAppFlow
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
import streamlit as st
import os
import httplib2
from googleapiclient.discovery import build
from google_auth_httplib2 import AuthorizedHttp

SCOPES = ['https://www.googleapis.com/auth/calendar']

def get_calendar_service():
    creds = None

    # Load token if exists
    if os.path.exists("token.json"):
        creds = Credentials.from_authorized_user_file("token.json", SCOPES)

    # Refresh or create credentials
    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:
            creds.refresh(Request())
        else:
            flow = InstalledAppFlow.from_client_secrets_file("credentials.json", SCOPES)
            try:
                # Try local server first
                creds = flow.run_local_server(port=8080)
            except OSError:
                # If port 8080 is in use, fallback to console
                st.warning("Port 8080 busy, fallback to manual authorization")
                creds = flow.run_console()

        # Save the credentials for next time
        with open("token.json", "w") as token:
            token.write(creds.to_json())
        st.success("✅ Token created and saved.")

    # Build service
    http = httplib2.Http()
    authed_http = AuthorizedHttp(creds, http=http)
    service = build("calendar", "v3", http=authed_http)
    return service
