#!/usr/bin/env python3
# -*- coding: utf-8 -*-
import cgi
import mysql.connector
import html
import cgitb
import http.cookies
import os
cgitb.enable()

print("Content-Type: text/html; charset=utf-8\n")

form = cgi.FieldStorage()
action = form.getvalue("action", "")
semester = form.getvalue("semester", "")
year = form.getvalue("year", "2026_2027")

# Read session cookie
cookie = http.cookies.SimpleCookie()
cookie_string = os.environ.get('HTTP_COOKIE', '')
if cookie_string:
    cookie.load(cookie_string)

session_user = cookie.get('session_user')
session_role = cookie.get('session_role')

# Only root can create databases
if not session_user or session_user.value != "root":
    print("<script>alert('Only root can create databases'); window.location.href='index.py';</script>")
    exit()

def create_school_database(db_name):
    """Create a new school year database with all necessary tables"""
    try:
        conn = mysql.connector.connect(
            host="localhost",
            user="root",
            password="root"
        )
        cursor = conn.cursor()
        
        # Create database
        cursor.execute(f"CREATE DATABASE IF NOT EXISTS `{db_name}`")
        cursor.execute(f"USE `{db_name}`")
        
        # Create students table
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS students (
                studid INT PRIMARY KEY,
                studname TEXT,
                studadd TEXT,
                studcrs TEXT,
                studgender TEXT,
                yrlvl TEXT
            )
        """)
        
        # Create subjects table
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS subjects (
                subjid INT PRIMARY KEY,
                subjcode TEXT,
                subjdesc TEXT,
                subjunits INT,
                subjsched TEXT
            )
        """)
        
        # Create teachers table
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS teachers (
                TID INT PRIMARY KEY,
                TName TEXT,
                TDept TEXT,
                TAdd TEXT,
                TContact TEXT,
                TStatus TEXT
            )
        """)
        
        # Create enroll table (student-subject relationship)
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS enroll (
                eid INT AUTO_INCREMENT PRIMARY KEY,
                studid INT,
                subjid INT,
                evaluation TEXT,
                FOREIGN KEY (studid) REFERENCES students(studid),
                FOREIGN KEY (subjid) REFERENCES subjects(subjid)
            )
        """)
        
        # Create assign table (teacher-subject relationship)
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS assign (
                SubjID INT,
                TID INT,
                PRIMARY KEY (SubjID, TID),
                FOREIGN KEY (SubjID) REFERENCES subjects(subjid),
                FOREIGN KEY (TID) REFERENCES teachers(TID)
            )
        """)
        
        conn.commit()
        conn.close()
        return True, f"Database {db_name} created successfully."
    except Exception as e:
        return False, str(e)

# Handle database creation
if action == "create" and semester:
    semester_map = {
        "1st_sem": "1stsem",
        "2nd_sem": "2ndsem",
        "summer": "summer"
    }
    
    semester_name = semester_map.get(semester, semester)
    db_name = f"{semester_name}_sy{year}"
    
    success, message = create_school_database(db_name)
    
    if success:
        print(f"""
        <script>
            alert('{message}');
            window.history.back();
        </script>
        """)
    else:
        print(f"""
        <script>
            alert('Error: {html.escape(message)}');
            window.location.href = 'create_db.py';
        </script>
        """)
else:
    # Show creation form
    print("""
    <!DOCTYPE html>
    <html>
    <head>
        <title>Create Database</title>
        <style>
            body {
                font-family: Arial, sans-serif;
                background-color: #f5f5f5;
                padding: 20px;
            }
            .container {
                max-width: 600px;
                margin: 0 auto;
                background: white;
                padding: 30px;
                border-radius: 8px;
                box-shadow: 0 2px 10px rgba(0,0,0,0.1);
            }
            h2 {
                color: #4a69bd;
                margin-top: 0;
            }
            .form-group {
                margin-bottom: 20px;
            }
            label {
                display: block;
                margin-bottom: 5px;
                font-weight: bold;
            }
            select, input {
                width: 100%;
                padding: 10px;
                border: 1px solid #ddd;
                border-radius: 4px;
                box-sizing: border-box;
            }
            button {
                background: #4a69bd;
                color: white;
                padding: 12px 30px;
                border: none;
                border-radius: 4px;
                cursor: pointer;
                font-size: 16px;
                font-weight: bold;
            }
            button:hover {
                background: #3d5aa8;
            }
            .back-link {
                display: inline-block;
                margin-top: 20px;
                color: #4a69bd;
                text-decoration: none;
            }
        </style>
    </head>
    <body>
        <div class="container">
            <h2>Create New School Year Database</h2>
            <form action="create_db.py" method="post">
                <input type="hidden" name="action" value="create">
                
                <div class="form-group">
                    <label>Semester:</label>
                    <select name="semester" required>
                        <option value="">Select Semester</option>
                        <option value="1st_sem">1st Semester</option>
                        <option value="2nd_sem">2nd Semester</option>
                        <option value="summer">Summer</option>
                    </select>
                </div>
                
                <div class="form-group">
                    <label>School Year:</label>
                    <input type="text" name="year" value="2026_2027" required>
                    <small style="color: #666;">Format: YYYY_YYYY (e.g., 2026_2027)</small>
                </div>
                
                <button type="submit">Create Database</button>
            </form>
            
            <a href="index.py" class="back-link">&larr; Back to Login</a>
        </div>
    </body>
    </html>
    """)