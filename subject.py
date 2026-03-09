#!/usr/bin/env python3
import cgi
import mysql.connector
import html
import cgitb
import http.cookies
import os
cgitb.enable()

# Session management - CHECK LOGIN BEFORE OUTPUT
cookie = http.cookies.SimpleCookie()
cookie_string = os.environ.get('HTTP_COOKIE', '')
if cookie_string:
    cookie.load(cookie_string)

session_user = cookie.get('session_user')
session_db = cookie.get('session_db')
session_role = cookie.get('session_role')

if not session_user or not session_db:
    print("Content-Type: text/html\n")
    print("<script>alert('Please login first'); window.location.href='index.py';</script>")
    exit()

user_role = session_role.value if session_role else None
logged_in_user = session_user.value
current_database = session_db.value

form = cgi.FieldStorage()
action = form.getvalue("action", "")
subject_id = form.getvalue("subject_id", "")
code = html.escape(form.getvalue("subjcode", ""))
description = html.escape(form.getvalue("subjdesc", ""))
units = form.getvalue("subjunits", "")
schedule = html.escape(form.getvalue("subjsched", ""))
student_id = form.getvalue("student_id", "")
selected_subject = form.getvalue("selected_subject", "")

# Check if student is trying to insert - show access denied
if action == "insert" and user_role == "student":
    print("Content-Type: text/html\n")
    print("<script>alert('Access Denied: Students cannot add subjects'); window.location.href = 'subject.py';</script>")
    exit()

# Check if student is trying to update or delete - show access denied
if (action == "update" or action == "delete") and user_role == "student":
    print("Content-Type: text/html\n")
    print("<script>alert('Access Denied: Students cannot modify subjects'); window.location.href = 'subject.py';</script>")
    exit()

print("Content-Type: text/html\n")

def get_next_subject_id(cursor):
    """Get the next available subject ID starting from 2000"""
    cursor.execute("SELECT subjid FROM subjects ORDER BY subjid")
    existing_ids = [row[0] for row in cursor.fetchall()]
    
    next_id = 2000
    while next_id in existing_ids:
        next_id += 1
    return next_id

def reindex_subjects(cursor):
    """Reindex subject IDs to maintain sequential order from 2000"""
    cursor.execute("SELECT subjid, subjcode, subjdesc, subjunits, subjsched FROM subjects ORDER BY subjid")
    subjects = cursor.fetchall()
    
    if not subjects:
        cursor.execute("DELETE FROM enroll")
        try:
            cursor.execute("DELETE FROM assign")
        except:
            pass
        return
    
    needs_reindex = False
    expected_id = 2000
    for subject in subjects:
        if subject[0] != expected_id:
            needs_reindex = True
            break
        expected_id += 1
    
    if not needs_reindex:
        return
    
    cursor.execute("SET FOREIGN_KEY_CHECKS = 0")
    
    cursor.execute("""
        CREATE TEMPORARY TABLE temp_subjects (
            subjid INT PRIMARY KEY,
            subjcode TEXT,
            subjdesc TEXT,
            subjunits INT,
            subjsched TEXT
        )
    """)
    
    cursor.execute("CREATE TEMPORARY TABLE temp_enroll AS SELECT * FROM enroll WHERE 1=0")
    cursor.execute("CREATE TEMPORARY TABLE temp_assign AS SELECT * FROM assign WHERE 1=0")
    
    id_mapping = {}
    new_id = 2000
    for subject in subjects:
        old_id = subject[0]
        id_mapping[old_id] = new_id
        cursor.execute(
            "INSERT INTO temp_subjects VALUES (%s, %s, %s, %s, %s)",
            (new_id, subject[1], subject[2], subject[3], subject[4])
        )
        new_id += 1
    
    cursor.execute("SELECT studid, subjid FROM enroll")
    enrollments = cursor.fetchall()
    for enroll in enrollments:
        stud_id, old_subj_id = enroll
        if old_subj_id in id_mapping:
            cursor.execute(
                "INSERT INTO temp_enroll (studid, subjid) VALUES (%s, %s)",
                (stud_id, id_mapping[old_subj_id])
            )
    
    try:
        cursor.execute("SELECT SubjID, TID FROM assign")
        assignments = cursor.fetchall()
        for assign in assignments:
            old_subj_id, tid = assign
            if old_subj_id in id_mapping:
                cursor.execute(
                    "INSERT INTO temp_assign (SubjID, TID) VALUES (%s, %s)",
                    (id_mapping[old_subj_id], tid)
                )
    except:
        pass
    
    cursor.execute("DELETE FROM enroll")
    try:
        cursor.execute("DELETE FROM assign")
    except:
        pass
    cursor.execute("DELETE FROM subjects")
    
    cursor.execute("INSERT INTO subjects SELECT * FROM temp_subjects")
    cursor.execute("INSERT INTO enroll SELECT eid, studid, subjid, evaluation FROM temp_enroll")
    try:
        cursor.execute("INSERT INTO assign SELECT * FROM temp_assign")
    except:
        pass
    
    cursor.execute("DROP TEMPORARY TABLE temp_subjects")
    cursor.execute("DROP TEMPORARY TABLE temp_enroll")
    cursor.execute("DROP TEMPORARY TABLE temp_assign")
    
    cursor.execute("SET FOREIGN_KEY_CHECKS = 1")

try:
    conn = mysql.connector.connect(
        host="localhost",
        user="root",
        password="root",
        database=current_database  # Use session database
    )
    cursor = conn.cursor()
    
    if action == "insert" and code and description and units and schedule:
        # STUDENTS CANNOT INSERT SUBJECTS - handled earlier with logout
        next_id = get_next_subject_id(cursor)
        cursor.execute(
            "INSERT INTO subjects (subjid, subjcode, subjdesc, subjunits, subjsched) VALUES (%s, %s, %s, %s, %s)",
            (next_id, code, description, units, schedule)
        )
        conn.commit()
        subject_id = ""
        code = description = units = schedule = ""
        
    elif action == "update" and subject_id and code and description and units and schedule:
        cursor.execute(
            "UPDATE subjects SET subjcode=%s, subjdesc=%s, subjunits=%s, subjsched=%s WHERE subjid=%s",
            (code, description, units, schedule, subject_id)
        )
        conn.commit()
        subject_id = ""
        code = description = units = schedule = ""
        
    elif action == "delete" and subject_id:
        try:
            cursor.execute("DELETE FROM enroll WHERE subjid=%s", (subject_id,))
            cursor.execute("DELETE FROM assign WHERE SubjID=%s", (subject_id,))
            cursor.execute("DELETE FROM subjects WHERE subjid=%s", (subject_id,))
            conn.commit()
            reindex_subjects(cursor)
            conn.commit()
            subject_id = ""
            selected_subject = ""
        except Exception as delete_error:
            conn.rollback()
            print(f"Content-Type: text/html\n\n<h2>Delete Error</h2><pre>{html.escape(str(delete_error))}</pre>")
            import sys
            sys.exit()
    
    cursor.execute("""
        SELECT s.subjid, s.subjcode, s.subjdesc, s.subjunits, s.subjsched,
               COUNT(e.studid) as num_students
        FROM subjects s
        LEFT JOIN enroll e ON s.subjid = e.subjid
        GROUP BY s.subjid, s.subjcode, s.subjdesc, s.subjunits, s.subjsched
        ORDER BY s.subjid
    """)
    subjects = cursor.fetchall()
    
    if not subject_id:
        next_subject_id = get_next_subject_id(cursor)
    else:
        next_subject_id = subject_id
    
    enrolled_students = []
    if selected_subject:
        cursor.execute("""
            SELECT st.studid, st.studname, st.studadd, st.studgender, st.studcrs, st.yrlvl 
            FROM students st
            JOIN enroll e ON st.studid = e.studid
            WHERE e.subjid = %s
            ORDER BY st.studid
        """, (selected_subject,))
        enrolled_students = cursor.fetchall()
        
    subject_data = None
    if subject_id:
        cursor.execute("""
            SELECT subjcode, subjdesc, subjunits, subjsched
            FROM subjects 
            WHERE subjid = %s
        """, (subject_id,))
        result = cursor.fetchone()
        if result:
            subject_data = result
            code, description, units, schedule = result
    
    print(f"""
<!DOCTYPE html>
<html>
<head>
    <title>Subject Management</title>
    <style>
        body {{ font-family: Arial, sans-serif; margin: 0; padding: 0; background-color: #f5f5f5; }}
        .header {{
            background-color: #4a69bd;
            color: white;
            padding: 20px;
            display: flex;
            align-items: center;
            gap: 20px;
        }}
        .header img {{
            width: 60px;
            height: 60px;
            background: white;
            padding: 10px;
        }}
        .header-text h1 {{
            margin: 0;
            font-size: 24px;
        }}
        .header-text p {{
            margin: 5px 0 0 0;
            font-size: 14px;
        }}
        .nav {{
            background: white;
            padding: 10px 20px;
            border-bottom: 2px solid #ddd;
            display: flex;
            gap: 20px;
            align-items: center;
        }}
        .nav a {{
            color: #333;
            text-decoration: none;
            font-weight: bold;
            padding: 5px 10px;
        }}
        .nav a:hover {{
            background: #f0f0f0;
        }}
        .nav .active {{
            text-decoration: underline;
        }}
        .nav select {{
            padding: 5px 10px;
            border: 1px solid #ccc;
        }}
        .logout {{
            margin-left: auto;
            color: #d32f2f !important;
        }}
        .container {{ display: flex; gap: 20px; padding: 20px; }}
        .form-section {{ background: white; padding: 20px; border: 1px solid #ccc; width: 300px; }}
        .table-section {{ background: white; padding: 20px; border: 1px solid #ccc; flex: 1; }}
        table {{ border-collapse: collapse; width: 100%; margin: 10px 0; }}
        th, td {{ border: 1px solid #000; padding: 8px; text-align: left; }}
        th {{ background-color: #f0f0f0; font-weight: bold; }}
        tr:hover {{ background-color: #e8e8e8; cursor: pointer; }}
        input[type="text"] {{ width: 100%; padding: 5px; margin: 5px 0; box-sizing: border-box; }}
        input[type="submit"] {{ padding: 8px 15px; margin: 5px 5px 5px 0; cursor: pointer; }}
        .form-group {{ margin-bottom: 10px; }}
        label {{ display: block; font-weight: bold; margin-bottom: 3px; }}
        h3 {{ margin-top: 0; color: #333; border-bottom: 2px solid #666; padding-bottom: 5px; }}
        .info-text {{ background: #f0f0f0; padding: 5px; margin: 5px 0; border: 1px solid #ccc; }}
    </style>
    <script>
        function fillSubjectForm(id, code, desc, units, sched) {{
            document.getElementById("subject_id").value = id;
            document.getElementById("subjcode").value = code;
            document.getElementById("subjdesc").value = desc;
            document.getElementById("subjunits").value = units;
            document.getElementById("subjsched").value = sched;
            
            // Update navigation links with selected subject
            document.getElementById("students-link").href = 'student.py?selected_subject_id=' + id;
            document.getElementById("teachers-link").href = 'teacher.py?selected_subject_id=' + id;
            
            window.location.href = 'subject.py?subject_id=' + id + '&selected_subject=' + id;
        }}
        
        function setAction(actionType) {{
            document.getElementById("action").value = actionType;
        }}
        
        function goToTeacher(subjId) {{
            window.location.href = 'teacher.py?selected_subject_id=' + subjId;
        }}
        
        function handleDBAction(value) {{
            if (value) {{
                if (confirm('Create database for ' + value + '?')) {{
                    window.location.href = 'create_db.py?action=create&semester=' + value;
                }}
                document.getElementById('create-db-dropdown').value = '';
            }}
        }}
    </script>
</head>
<body>
    <div class="header">
        <img src="data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 100 100'%3E%3Ctext y='75' font-size='80' fill='%234a69bd'%3EU%3C/text%3E%3C/svg%3E" alt="University Logo">
        <div class="header-text">
            <h1>STUDENT INFORMATION SYSTEM</h1>
            <p>UNIVERSITY NAME</p>
        </div>
    </div>
    
    <div class="nav">
        <a href="student.py?selected_subject_id={selected_subject if selected_subject else ''}" id="students-link">Students</a>
        <a href="subject.py" class="active">Subjects</a>
        <a href="teacher.py?selected_subject_id={selected_subject if selected_subject else ''}" id="teachers-link">Teachers</a>
        <select id="create-db-dropdown" onchange="handleDBAction(this.value)">
            <option value="">Create DB</option>
            <option value="1st_sem">1st Sem</option>
            <option value="2nd_sem">2nd Sem</option>
            <option value="summer">Summer</option>
        </select>
        <a href="#" onclick="return confirmLogout()" class="logout">Logout ({logged_in_user})</a>
    </div>
    
    <script>
        function confirmLogout() {{
            if (confirm('Are you sure you want to logout?')) {{
                window.location.href = 'index.py?action=logout';
                return true;
            }}
            return false;
        }}
    </script>
    
    <div class="container">
        <div class="form-section">
            <h3>Subject Form</h3>
            <form action="subject.py" method="post">
                <input type="hidden" name="action" id="action">
                <input type="hidden" name="subject_id" id="subject_id" value="{subject_id}">
                <input type="hidden" name="student_id" value="{student_id}">
                <input type="hidden" name="selected_subject" value="{selected_subject}">
                
                <div class="form-group">
                    <label>Subject ID:</label>
                    <div class="info-text">{next_subject_id}</div>
                </div>
                
                <div class="form-group">
                    <label>Subject Code:</label>
                    <input type="text" name="subjcode" id="subjcode" value="{code}">
                </div>
                
                <div class="form-group">
                    <label>Description:</label>
                    <input type="text" name="subjdesc" id="subjdesc" value="{description}">
                </div>
                
                <div class="form-group">
                    <label>Units:</label>
                    <input type="text" name="subjunits" id="subjunits" value="{units}">
                </div>
                
                <div class="form-group">
                    <label>Schedule:</label>
                    <input type="text" name="subjsched" id="subjsched" value="{schedule}">
                </div>
                
                <input type="submit" value="Insert" onclick="setAction('insert')">
                <input type="submit" value="Update" onclick="setAction('update')">
                <input type="submit" value="Delete" onclick="setAction('delete')">
            </form>
        </div>
        
        <div class="table-section">
            <h3>Subjects Table for: {current_database}</h3>
            
            <table>
                <tr>
                    <th>ID</th>
                    <th>Code</th>
                    <th>Description</th>
                    <th>Units</th>
                    <th>Schedule</th>
                    <th>#Students</th>
                </tr>
    """)
    
    for subject in subjects:
        subj_id, subj_code, subj_desc, subj_units, subj_sched, num_students = subject
        
        print(f"""
            <tr onclick="fillSubjectForm('{subj_id}', '{html.escape(str(subj_code))}', '{html.escape(str(subj_desc))}', '{subj_units}', '{html.escape(str(subj_sched))}')">
                <td>{subj_id}</td>
                <td>{html.escape(str(subj_code))}</td>
                <td>{html.escape(str(subj_desc))}</td>
                <td>{subj_units}</td>
                <td>{html.escape(str(subj_sched))}</td>
                <td>{num_students}</td>
            </tr>
        """)
    
    print(f"""
            </table>
            
            <h3>Students Enrolled in Subject ID {selected_subject if selected_subject else '____'}</h3>
            <table>
                <tr>
                    <th>ID</th>
                    <th>Name</th>
                    <th>Address</th>
                    <th>Gender</th>
                    <th>Course</th>
                    <th>Year Level</th>
                </tr>
    """)
    
    if enrolled_students:
        for student in enrolled_students:
            stud_id, stud_name, stud_add, stud_gender, stud_crs, stud_yr = student
            print(f"""
                <tr>
                    <td>{stud_id}</td>
                    <td>{html.escape(str(stud_name))}</td>
                    <td>{html.escape(str(stud_add))}</td>
                    <td>{html.escape(str(stud_gender))}</td>
                    <td>{html.escape(str(stud_crs))}</td>
                    <td>{html.escape(str(stud_yr))}</td>
                </tr>
            """)
    elif selected_subject:
        print('<tr><td colspan="6" style="text-align:center;">No students enrolled in this subject</td></tr>')
    else:
        print('<tr><td colspan="6" style="text-align:center;">Click a subject row above to view enrolled students</td></tr>')
    
    print("""
            </table>
        </div>
    </div>
</body>
</html>
    """)

except Exception as e:
    print(f"<h2>Error</h2><pre>{html.escape(str(e))}</pre>")
finally:
    if 'conn' in locals():
        conn.close()