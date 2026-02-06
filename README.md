# News Crawler MVP (Streamlit)

## Setup

1. Create and activate a virtual environment.
2. Install dependencies:

   pip install -r requirements.txt

3. Create a .env file (copy from .env.example) and set Naver API keys:

   NAVER_CLIENT_ID=your_client_id
   NAVER_CLIENT_SECRET=your_client_secret

4. Run the app:

   streamlit run app.py

## Notes

- Naver News API requires client credentials.
- Do not commit .env to source control.
- Google News RSS does not require a key, but the feed URL format can change.
