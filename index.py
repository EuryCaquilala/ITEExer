#!/usr/bin/env python3
import cgi
import mysql.connector
import html
import cgitb
import hashlib
import http.cookies
import os
cgitb.enable()

form = cgi.FieldStorage()
action = form.getvalue("action", "")
username = form.getvalue("username", "")
password = form.getvalue("password", "")
school_year = form.getvalue("school_year", "")

# Read session cookie
cookie = http.cookies.SimpleCookie()
cookie_string = os.environ.get('HTTP_COOKIE', '')

# Debug: Log cookie info
with open('C:/inetpub/wwwroot/login_debug.txt', 'a') as f:
    f.write(f"Cookie string from environment: '{cookie_string}'\n")

if cookie_string:
    cookie.load(cookie_string)

session_user = cookie.get('session_user')
session_db = cookie.get('session_db')
session_role = cookie.get('session_role')

# Debug: Log what we got
with open('C:/inetpub/wwwroot/login_debug.txt', 'a') as f:
    f.write(f"session_user: {session_user.value if session_user else 'None'}\n")
    f.write(f"session_role: {session_role.value if session_role else 'None'}\n")
    f.write(f"action: {action}\n\n")

def get_user_role(username):
    """Determine if user is root, teacher, or student based on ID"""
    if username == "root":
        return "root"
    try:
        # Extract leading digits only (e.g. "1000juan" -> "1000")
        import re
        match = re.match(r'^(\d+)', username)
        if not match:
            return None
        user_id = int(match.group(1))
        if user_id >= 3000:
            return "teacher"
        elif user_id >= 1000:
            return "student"
    except:
        pass
    return None

def get_available_databases():
    """Get list of all school year databases"""
    try:
        conn = mysql.connector.connect(
            host="localhost",
            user="root",
            password="root"
        )
        cursor = conn.cursor()
        cursor.execute("SHOW DATABASES")
        all_dbs = [db[0] for db in cursor.fetchall()]
        
        # Filter for school year databases
        school_dbs = []
        for db in all_dbs:
            if db.endswith('_sy2026_2027') or db.endswith('_sy2025_2026') or 'sem' in db.lower() or 'summer' in db.lower():
                school_dbs.append(db)
        
        conn.close()
        return sorted(school_dbs)
    except:
        return []

def get_user_databases(username):
    """Get databases that a specific user (student/teacher) has access to"""
    try:
        all_dbs = get_available_databases()
        user_dbs = []
        
        for db in all_dbs:
            try:
                conn = mysql.connector.connect(
                    host="localhost",
                    user="root",
                    password="root",
                    database=db
                )
                cursor = conn.cursor()
                
                # Check if user exists in students or teachers table by ID AND name
                try:
                    # Extract leading digits only (e.g. "1000juan" -> 1000)
                    import re
                    match = re.match(r'^(\d+)', username)
                    if not match:
                        continue
                    user_id = int(match.group(1))
                    # Extract name part after the digits
                    user_name = username[match.end():]

                    if user_id >= 3000:  # Teacher
                        cursor.execute("SELECT TID FROM teachers WHERE TID = %s AND TName = %s", (user_id, user_name))
                    else:  # Student
                        cursor.execute("SELECT studid FROM students WHERE studid = %s AND studname = %s", (user_id, user_name))
                    
                    if cursor.fetchone():
                        user_dbs.append(db)
                except:
                    pass
                
                conn.close()
            except:
                continue
        
        return user_dbs
    except:
        return []

def verify_login(username, password):
    """Verify username and password against MySQL users"""
    try:
        conn = mysql.connector.connect(
            host="localhost",
            user=username,
            password=password
        )
        conn.close()
        return True
    except Exception as e:
        # Debug: write error to a log file
        with open('C:/inetpub/wwwroot/login_debug.txt', 'a') as f:
            f.write(f"Login failed for {username}: {str(e)}\n")
        return False

# Handle logout
if action == "logout":
    print("Content-Type: text/html")
    print("Set-Cookie: session_user=; expires=Thu, 01 Jan 1970 00:00:00 GMT; Path=/")
    print("Set-Cookie: session_db=; expires=Thu, 01 Jan 1970 00:00:00 GMT; Path=/")
    print("Set-Cookie: session_role=; expires=Thu, 01 Jan 1970 00:00:00 GMT; Path=/")
    print()
    print("""
    <script>
        window.location.href = 'index.py';
    </script>
    """)
    exit()

# Handle school year selection
if action == "continue" and session_user and school_year:
    role = get_user_role(session_user.value)
    
    # Verify user has access to this database (unless root)
    if role != "root":
        user_dbs = get_user_databases(session_user.value)
        if school_year not in user_dbs:
            print("Content-Type: text/html\n")
            print(f"""
            <script>
                alert('You do not have access to {school_year}');
                window.location.href = 'index.py';
            </script>
            """)
            exit()
    
    # Set session database
    print("Content-Type: text/html")
    print(f"Set-Cookie: session_db={school_year}; Path=/")
    print()
    print("""
    <script>
        window.location.href = 'student.py';
    </script>
    """)
    exit()

# Handle login
if action == "login" and username and password:
    # Debug log
    with open('C:/inetpub/wwwroot/login_debug.txt', 'a') as f:
        f.write(f"Login attempt: username={username}, action={action}\n")
    
    if verify_login(username, password):
        with open('C:/inetpub/wwwroot/login_debug.txt', 'a') as f:
            f.write(f"Login successful for {username}\n")
        
        role = get_user_role(username)
        with open('C:/inetpub/wwwroot/login_debug.txt', 'a') as f:
            f.write(f"Role: {role}\n")
        
        if role:
            print("Content-Type: text/html")
            print(f"Set-Cookie: session_user={username}; Path=/")
            print(f"Set-Cookie: session_role={role}; Path=/")
            print()
            print("""
    <script>
        window.location.href = 'index.py';
    </script>
    """)
            exit()
        else:
            print("Content-Type: text/html\n")
            print("<script>alert('Invalid user role'); window.location.href='index.py';</script>")
            exit()
    else:
        with open('C:/inetpub/wwwroot/login_debug.txt', 'a') as f:
            f.write(f"Login failed for {username}\n")
        print("Content-Type: text/html\n")
        print("<script>alert('Invalid username or password'); window.location.href='index.py';</script>")
        exit()
else:
    print("Content-Type: text/html\n")

# Get available databases
if session_user:
    role = get_user_role(session_user.value)
    if role == "root":
        available_dbs = get_available_databases()
    else:
        available_dbs = get_user_databases(session_user.value)
    
    # Debug: Log available databases
    with open('C:/inetpub/wwwroot/login_debug.txt', 'a') as f:
        f.write(f"Available databases for {session_user.value}: {available_dbs}\n")
else:
    available_dbs = []

print(f"""
<!DOCTYPE html>
<html>
<head>
    <title>Student Information System - Login</title>
    <style>
        body {{
            font-family: Arial, sans-serif;
            margin: 0;
            padding: 0;
            background-color: #f5f5f5;
            display: flex;
            justify-content: center;
            align-items: center;
            min-height: 100vh;
        }}
        .login-container {{
            display: flex;
            width: 900px;
            background: white;
            box-shadow: 0 2px 10px rgba(0,0,0,0.1);
            border-radius: 8px;
            overflow: hidden;
        }}
        .login-left {{
            background-color: #4a69bd;
            color: white;
            padding: 40px;
            width: 350px;
            display: flex;
            flex-direction: column;
            justify-content: center;
        }}
        .login-left img {{
            width: 80px;
            height: 80px;
            background: white;
            padding: 15px;
            margin-bottom: 20px;
            border-radius: 50%;
        }}
        .login-left h1 {{
            margin: 0 0 10px 0;
            font-size: 24px;
        }}
        .login-left p {{
            margin: 0;
            font-size: 14px;
            opacity: 0.9;
        }}
        .login-right {{
            padding: 40px;
            flex: 1;
        }}
        .login-right h2 {{
            margin: 0 0 10px 0;
            color: #333;
        }}
        .login-right p {{
            margin: 0 0 30px 0;
            color: #666;
        }}
        .form-group {{
            margin-bottom: 20px;
        }}
        .form-group label {{
            display: block;
            margin-bottom: 5px;
            color: #333;
            font-weight: bold;
        }}
        .form-group input,
        .form-group select {{
            width: 100%;
            padding: 10px;
            border: 1px solid #ddd;
            border-radius: 4px;
            box-sizing: border-box;
            font-size: 14px;
        }}
        .form-group input:focus,
        .form-group select:focus {{
            outline: none;
            border-color: #4a69bd;
        }}
        .btn {{
            width: 100%;
            padding: 12px;
            background-color: #4a69bd;
            color: white;
            border: none;
            border-radius: 4px;
            font-size: 16px;
            cursor: pointer;
            font-weight: bold;
        }}
        .btn:hover {{
            background-color: #3d5aa8;
        }}
        .btn:disabled {{
            background-color: #ccc;
            cursor: not-allowed;
        }}
        #school-year-section {{
            display: {'block' if session_user and available_dbs else 'none'};
        }}
        #login-section {{
            display: {'none' if session_user and available_dbs else 'block'};
        }}
        .info-text {{
            background: #e3f2fd;
            padding: 10px;
            border-radius: 4px;
            margin-bottom: 20px;
            color: #1976d2;
            font-size: 14px;
        }}
    </style>
</head>
<body>
    <div class="login-container">
        <div class="login-left">
            <img src="data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 100 100'%3E%3Ctext y='75' font-size='80' fill='%234a69bd'%3EU%3C/text%3E%3C/svg%3E" alt="University Logo">
            <h1>STUDENT INFORMATION SYSTEM</h1>
            <p>UNIVERSITY NAME</p>
        </div>
        <div class="login-right">
            <div id="login-section">
                <h2>Login</h2>
                <p>Please login to continue</p>
                <form action="index.py" method="post">
                    <input type="hidden" name="action" value="login">
                    <div class="form-group">
                        <label>Username:</label>
                        <input type="text" name="username" value="{username}" required>
                    </div>
                    <div class="form-group">
                        <label>Password:</label>
                        <input type="password" name="password" required>
                    </div>
                    <button type="submit" class="btn">Login</button>
                </form>
            </div>
            
            <div id="school-year-section">
                <h2>Welcome to Student System</h2>
                <p>Please select a school year to continue</p>
                {'<div class="info-text">Logged in as: ' + html.escape(session_user.value if session_user else '') + '</div>' if session_user else ''}
                <form action="index.py" method="post">
                    <input type="hidden" name="action" value="continue">
                    <div class="form-group">
                        <label>School Year:</label>
                        <select name="school_year" required>
                            <option value="">Select School Year</option>
""")

for db in available_dbs:
    print(f'                            <option value="{db}">{db}</option>')

print(f"""
                        </select>
                    </div>
                    <button type="submit" class="btn">Continue</button>
                </form>
            </div>
        </div>
    </div>
</body>
</html>
""")