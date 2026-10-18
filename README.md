# BBF302E

A Flask project for the BBF302E course.

## Requirements

- Python 3.10 or newer
- pip

## Setup

1. **Get the project.** Clone the repository, or download it and open the project folder:

   ```bash
   git clone <repository-url>
   cd BBF302E
   ```

2. **Create a virtual environment.** This keeps the project's packages separate from your system Python:

   ```bash
   python3 -m venv env
   ```

3. **Activate the virtual environment:**

   - Linux / macOS:
     ```bash
     source env/bin/activate
     ```
   - Windows (PowerShell):
     ```powershell
     env\Scripts\Activate.ps1
     ```

   Your prompt shows `(env)` while it is active. Run `deactivate` to turn it off.

4. **Install the dependencies:**

   ```bash
   pip install -r requirements.txt
   ```

5. **(Optional) Add environment variables.** Put local settings and secrets in a `.env` file in the project root. Git ignores this file, so the values stay on your machine. For example:

   ```
   FLASK_DEBUG=1
   SECRET_KEY=change-me
   ```

## Running the project

With the virtual environment active:

```bash
python main.py
```

## Project structure

```
BBF302E/
├── env/               # Virtual environment (not committed)
├── main.py            # Entry point
├── requirements.txt   # Python dependencies
├── .gitignore         # Files Git should ignore
└── README.md
```

## Dependencies

| Package       | Purpose                                         |
|---------------|-------------------------------------------------|
| Flask         | Web framework                                   |
| python-dotenv | Loads settings from the `.env` file             |
| gunicorn      | Production server (Linux/macOS, not needed for local development) |
