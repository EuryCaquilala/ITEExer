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

print("Content-Type: text/html\n")

form = cgi.FieldStorage()
action = form.getvalue("action", "")
student_id = form.getvalue("student_id", "")
name = html.escape(form.getvalue("studname", ""))
address = html.escape(form.getvalue("studadd", ""))
gender = html.escape(form.getvalue("studgender", ""))
course = html.escape(form.getvalue("studcrs", ""))
year = html.escape(form.getvalue("yrlvl", ""))
selected_subject_id = form.getvalue("selected_subject_id", "")
drop_subject_id = form.getvalue("drop_subject_id", "")

def get_next_student_id(cursor):
    """Get the next available student ID (max existing + 1, starting from 1000)"""
    cursor.execute("SELECT MAX(studid) FROM students")
    result = cursor.fetchone()[0]
    return result + 1 if result else 1000

def create_mysql_user(student_id, student_name):
    """Create MySQL user for student with format: ID+name as username, AdDU+name as password"""
    username = f"{student_id}{student_name}"
    password = f"AdDU{student_name}"
    
    try:
        admin_conn = mysql.connector.connect(
            host="localhost",
            user="root",
            password="root"
        )
        cursor = admin_conn.cursor()
        
        # Check if user already exists
        cursor.execute("SELECT user FROM mysql.user WHERE user = %s", (username,))
        if cursor.fetchone():
            admin_conn.close()
            return  # User already exists
        
        # Create user
        cursor.execute(f"CREATE USER '{username}'@'localhost' IDENTIFIED BY '{password}'")
        
        # STUDENT PRIVILEGES - Read-only access plus ability to drop their own enrollments
        # Grant SELECT on all databases (read-only)
        cursor.execute(f"GRANT SELECT ON *.* TO '{username}'@'localhost'")
        
        # Grant DELETE only on enroll table (so students can drop subjects)
        cursor.execute(f"GRANT DELETE ON *.enroll TO '{username}'@'localhost'")
        
        cursor.execute("FLUSH PRIVILEGES")
        
        admin_conn.commit()
        admin_conn.close()
    except Exception as e:
        pass  # Silently fail if user creation fails

def revoke_mysql_user(student_id, student_name, database):
    """Revoke student's access to this database. Drop user entirely if no other databases remain."""
    username = f"{student_id}{student_name}"
    try:
        admin_conn = mysql.connector.connect(
            host="localhost",
            user="root",
            password="root"
        )
        cursor = admin_conn.cursor()

        # Check if user exists at all
        cursor.execute("SELECT user FROM mysql.user WHERE user = %s", (username,))
        if not cursor.fetchone():
            admin_conn.close()
            return

        # Revoke access to this specific database
        cursor.execute(f"REVOKE ALL PRIVILEGES ON `{database}`.* FROM '{username}'@'localhost'")

        # Check if student still exists in any other school database
        cursor.execute("SHOW DATABASES")
        all_dbs = [row[0] for row in cursor.fetchall()]
        school_dbs = [db for db in all_dbs if 'sem' in db.lower() or 'summer' in db.lower()]
        school_dbs = [db for db in school_dbs if db != database]

        still_exists = False
        for db in school_dbs:
            try:
                check_conn = mysql.connector.connect(
                    host="localhost", user="root", password="root", database=db
                )
                check_cursor = check_conn.cursor()
                check_cursor.execute("SELECT studid FROM students WHERE studid = %s", (student_id,))
                if check_cursor.fetchone():
                    still_exists = True
                check_conn.close()
                if still_exists:
                    break
            except:
                continue

        # Only drop user entirely if they don't exist in any other semester
        if not still_exists:
            cursor.execute(f"DROP USER '{username}'@'localhost'")

        cursor.execute("FLUSH PRIVILEGES")
        admin_conn.commit()
        admin_conn.close()
    except Exception as e:
        pass  # Silently fail

def reindex_students(cursor):
    """Reindex student IDs to maintain sequential order from 1000"""
    # Get all current students ordered by ID
    cursor.execute("SELECT studid, studname, studadd, studcrs, studgender, yrlvl FROM students ORDER BY studid")
    students = cursor.fetchall()
    
    if not students:
        # If no students left, clean up all enrollments
        cursor.execute("DELETE FROM enroll")
        return
    
    # Check if reindexing is needed
    needs_reindex = False
    expected_id = 1000
    for student in students:
        if student[0] != expected_id:
            needs_reindex = True
            break
        expected_id += 1
    
    if not needs_reindex:
        return  # Already sequential
    
    # Disable foreign key checks temporarily
    cursor.execute("SET FOREIGN_KEY_CHECKS = 0")
    
    # Create temporary table
    cursor.execute("""
        CREATE TEMPORARY TABLE temp_students (
            studid INT PRIMARY KEY,
            studname TEXT,
            studadd TEXT,
            studcrs TEXT,
            studgender TEXT,
            yrlvl TEXT
        )
    """)
    
    # Create temporary enrollments table
    cursor.execute("""
        CREATE TEMPORARY TABLE temp_enroll AS 
        SELECT * FROM enroll WHERE 1=0
    """)
    
    # Build ID mapping and insert into temp table
    id_mapping = {}
    new_id = 1000
    for student in students:
        old_id = student[0]
        id_mapping[old_id] = new_id
        cursor.execute(
            "INSERT INTO temp_students VALUES (%s, %s, %s, %s, %s, %s)",
            (new_id, student[1], student[2], student[3], student[4], student[5])
        )
        new_id += 1
    
    # Update enrollments with new IDs
    cursor.execute("SELECT studid, subjid FROM enroll")
    enrollments = cursor.fetchall()
    for enroll in enrollments:
        old_stud_id, subj_id = enroll
        if old_stud_id in id_mapping:
            cursor.execute(
                "INSERT INTO temp_enroll (studid, subjid) VALUES (%s, %s)",
                (id_mapping[old_stud_id], subj_id)
            )
    
    # Clear original tables
    cursor.execute("DELETE FROM enroll")
    cursor.execute("DELETE FROM students")
    
    # Copy from temp tables back
    cursor.execute("INSERT INTO students SELECT * FROM temp_students")
    cursor.execute("INSERT INTO enroll SELECT eid, studid, subjid, evaluation FROM temp_enroll")
    
    # Drop temp tables
    cursor.execute("DROP TEMPORARY TABLE temp_students")
    cursor.execute("DROP TEMPORARY TABLE temp_enroll")
    
    # Re-enable foreign key checks
    cursor.execute("SET FOREIGN_KEY_CHECKS = 1")

def check_schedule_conflict(cursor, student_id, new_subject_id):
    """Check if the new subject schedule conflicts with student's enrolled subjects"""
    # Get the schedule of the new subject
    cursor.execute("SELECT subjsched, subjcode FROM subjects WHERE subjid = %s", (new_subject_id,))
    result = cursor.fetchone()
    if not result:
        return None
    
    new_schedule, new_code = result
    if not new_schedule or new_schedule.strip() == "":
        return None
    
    # Parse new schedule
    new_parts = new_schedule.strip().split()
    
    if len(new_parts) < 2:
        # Simple format like "11" - exact match only
        cursor.execute("""
            SELECT s.subjsched
            FROM subjects s
            JOIN enroll e ON s.subjid = e.subjid
            WHERE e.studid = %s
        """, (student_id,))
        enrolled = cursor.fetchall()
        for (enrolled_schedule,) in enrolled:
            if enrolled_schedule and enrolled_schedule.strip() == new_schedule.strip():
                return enrolled_schedule
        return None
    
    # Format like "MWF 08:20-09:20"
    new_days = new_parts[0]
    try:
        new_start, new_end = new_parts[1].split('-')
        new_start = new_start.replace(':', '')
        new_end = new_end.replace(':', '')
    except:
        return None
    
    # Get all enrolled subjects for this student
    cursor.execute("""
        SELECT s.subjsched, s.subjcode
        FROM subjects s
        JOIN enroll e ON s.subjid = e.subjid
        WHERE e.studid = %s
    """, (student_id,))
    
    enrolled = cursor.fetchall()
    
    for (enrolled_schedule, enrolled_code) in enrolled:
        if not enrolled_schedule or enrolled_schedule.strip() == "":
            continue
        
        enrolled_parts = enrolled_schedule.strip().split()
        if len(enrolled_parts) < 2:
            continue
        
        enrolled_days = enrolled_parts[0]
        try:
            enrolled_start, enrolled_end = enrolled_parts[1].split('-')
            enrolled_start = enrolled_start.replace(':', '')
            enrolled_end = enrolled_end.replace(':', '')
        except:
            continue
        
        # Check if there's any day overlap
        day_overlap = any(day in enrolled_days for day in new_days)
        
        if day_overlap:
            # Check if time ranges overlap
            time_conflict = not (new_end <= enrolled_start or new_start >= enrolled_end)
            
            if time_conflict:
                return f"{enrolled_code} ({enrolled_schedule})"  # Conflict found
    
    return None  # No conflict

try:
    conn = mysql.connector.connect(
        host="localhost",
        user="root",
        password="root",
        database=current_database  # Use session database
    )
    cursor = conn.cursor()
    
    schedule_conflict = None
    
    if action == "insert" and name and address and gender and course and year:
        # ONLY ROOT CAN INSERT STUDENTS
        if user_role != "root":
            print("<script>alert('Access Denied: Only admin can add students'); window.location.href='student.py';</script>")
            conn.close()
            exit()
        
        next_id = get_next_student_id(cursor)
        cursor.execute(
            "INSERT INTO students (studid, studname, studadd, studcrs, studgender, yrlvl) VALUES (%s, %s, %s, %s, %s, %s)",
            (next_id, name, address, course, gender, year)
        )
        conn.commit()
        
        # CREATE MYSQL USER FOR THIS STUDENT
        create_mysql_user(next_id, name)
        
        student_id = ""
        name = address = gender = course = year = ""
        
    elif action == "update" and student_id and name and address and gender and course and year:
        # ONLY ROOT CAN UPDATE STUDENTS
        if user_role != "root":
            print("<script>alert('Access Denied: Only admin can update students'); window.location.href='student.py';</script>")
            conn.close()
            exit()
        cursor.execute(
            "UPDATE students SET studname=%s, studadd=%s, studcrs=%s, studgender=%s, yrlvl=%s WHERE studid=%s",
            (name, address, course, gender, year, student_id)
        )
        conn.commit()
        student_id = ""
        name = address = gender = course = year = ""
        
    elif action == "delete" and student_id:
        # ROOT AND TEACHERS CAN DELETE STUDENTS
        if user_role == "student":
            print("<script>alert('Access Denied: Students cannot delete students'); window.location.href='student.py';</script>")
            conn.close()
            exit()
        # Get student name before deleting (needed to drop MySQL user)
        cursor.execute("SELECT studname FROM students WHERE studid=%s", (student_id,))
        stud_row = cursor.fetchone()
        stud_name_to_drop = stud_row[0] if stud_row else None
        # First delete all enrollments for this student
        cursor.execute("DELETE FROM enroll WHERE studid=%s", (student_id,))
        # Then delete the student
        cursor.execute("DELETE FROM students WHERE studid=%s", (student_id,))
        conn.commit()
        # REVOKE MYSQL USER ACCESS FOR THIS STUDENT
        if stud_name_to_drop:
            revoke_mysql_user(student_id, stud_name_to_drop, current_database)
        student_id = ""
        name = address = gender = course = year = ""
    
    elif action == "enroll" and student_id and selected_subject_id:
        # Check for schedule conflict before enrolling
        conflict = check_schedule_conflict(cursor, student_id, selected_subject_id)
        if conflict:
            schedule_conflict = conflict
        else:
            try:
                # Check if student exists
                cursor.execute("SELECT studid FROM students WHERE studid = %s", (student_id,))
                student_exists = cursor.fetchone()
                
                if student_exists:
                    # Check if subject exists
                    cursor.execute("SELECT subjid FROM subjects WHERE subjid = %s", (selected_subject_id,))
                    subject_exists = cursor.fetchone()
                    
                    if subject_exists:
                        cursor.execute("INSERT INTO enroll (studid, subjid) VALUES (%s, %s)", (student_id, selected_subject_id))
                        conn.commit()
            except mysql.connector.IntegrityError:
                pass  # Already enrolled
    
    elif action == "drop" and student_id and drop_subject_id:
        # ONLY STUDENTS AND ROOT CAN DROP SUBJECTS
        if user_role == "teacher":
            print("<script>alert('Access Denied: Teachers cannot drop subjects'); window.location.href='student.py';</script>")
            conn.close()
            exit()
        try:
            cursor.execute("DELETE FROM enroll WHERE studid=%s AND subjid=%s", (student_id, drop_subject_id))
            conn.commit()
        except Exception as e:
            pass
    
    # Get all students with total units
    cursor.execute("""
        SELECT s.studid, s.studname, s.studadd, s.studgender, s.studcrs, s.yrlvl,
               COALESCE(SUM(subj.subjunits), 0) as total_units
        FROM students s
        LEFT JOIN enroll e ON s.studid = e.studid
        LEFT JOIN subjects subj ON e.subjid = subj.subjid
        GROUP BY s.studid, s.studname, s.studadd, s.studgender, s.studcrs, s.yrlvl
        ORDER BY s.studid
    """)
    students = cursor.fetchall()
    
    if not student_id:
        next_student_id = get_next_student_id(cursor)
    else:
        next_student_id = student_id
    
    # Get enrolled subjects for selected student
    enrolled_subjects = []
    if student_id:
        cursor.execute("""
            SELECT s.subjid, s.subjcode, s.subjdesc, s.subjunits, s.subjsched
            FROM subjects s
            JOIN enroll e ON s.subjid = e.subjid
            WHERE e.studid = %s
            ORDER BY s.subjid
        """, (student_id,))
        enrolled_subjects = cursor.fetchall()
    
    # Get current student data for form
    student_data = None
    if student_id:
        cursor.execute("""
            SELECT studname, studadd, studgender, studcrs, yrlvl
            FROM students 
            WHERE studid = %s
        """, (student_id,))
        result = cursor.fetchone()
        if result:
            student_data = result
            name, address, gender, course, year = result
    
    print(f"""
<!DOCTYPE html>
<html>
<head>
    <title>Student Management</title>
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
        .enroll-box {{
            background: #e8f5e9;
            border: 2px solid #4caf50;
            padding: 10px;
            margin-top: 10px;
            text-align: center;
        }}
        .enroll-button {{
            background: #4caf50;
            color: white;
            border: none;
            padding: 10px;
            width: 100%;
            cursor: pointer;
            font-size: 14px;
        }}
        .drop-button {{
            background: #f44336;
            color: white;
            border: none;
            padding: 10px;
            width: 100%;
            cursor: pointer;
            font-size: 14px;
        }}
        .conflict-warning {{
            background: #ffebee;
            border: 2px solid #f44336;
            color: #c62828;
            padding: 10px;
            margin: 10px 0;
            border-radius: 4px;
            font-weight: bold;
        }}
    </style>
    <script>
        function fillStudentForm(id, name, address, gender, course, year) {{
            document.getElementById("student_id").value = id;
            document.getElementById("studname").value = name;
            document.getElementById("studadd").value = address;
            document.getElementById("studgender").value = gender;
            document.getElementById("studcrs").value = course;
            document.getElementById("yrlvl").value = year;
            
            // Get current selected_subject_id from the hidden field
            var selectedSubjId = document.getElementById("selected_subject_id").value;
            
            // Update navigation links
            document.getElementById("subjects-link").href = 'subject.py?student_id=' + id;
            document.getElementById("teachers-link").href = 'teacher.py?student_id=' + id;
            
            // Preserve selected_subject_id when redirecting
            var url = 'student.py?student_id=' + id;
            if (selectedSubjId) {{
                url += '&selected_subject_id=' + selectedSubjId;
            }}
            window.location.href = url;
        }}
        
        function setAction(actionType) {{
            document.getElementById("action").value = actionType;
        }}
        
        var selectedSubjectToDrop = null;
        
        function selectSubjectToDrop(subjectId, code, desc) {{
            // Deselect all rows
            var rows = document.querySelectorAll('#enrolled-subjects-table tr');
            rows.forEach(function(row) {{
                row.style.backgroundColor = '';
            }});
            
            selectedSubjectToDrop = subjectId;
            
            // Highlight selected row
            event.currentTarget.style.backgroundColor = '#ffcccc';
            
            // Show the drop button with subject and student IDs
            var dropBox = document.getElementById('drop-box');
            var dropButton = document.getElementById('drop-button');
            var studentId = document.getElementById('student_id').value;
            dropButton.value = 'Drop Subject ID: ' + subjectId + ' of Student ID: ' + studentId;
            dropBox.style.display = 'block';
        }}
        
        function dropSubject() {{
            if (selectedSubjectToDrop) {{
                var studentId = document.getElementById('student_id').value;
                window.location.href = 'student.py?action=drop&student_id=' + studentId + '&drop_subject_id=' + selectedSubjectToDrop;
            }}
        }}
        
        function goToSubject(subjId) {{
            window.location.href = 'subject.py?subject_id=' + subjId + '&selected_subject=' + subjId;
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
        <a href="student.py" class="active">Students</a>
        <a href="subject.py" id="subjects-link">Subjects</a>
        <a href="teacher.py" id="teachers-link">Teachers</a>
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
            <h3>Student Form</h3>
            <form action="student.py" method="post">
                <input type="hidden" name="action" id="action">
                <input type="hidden" name="student_id" id="student_id" value="{student_id}">
                <input type="hidden" name="selected_subject_id" id="selected_subject_id" value="{selected_subject_id}">
                
                <div class="form-group">
                    <label>Student ID:</label>
                    <div class="info-text">{next_student_id}</div>
                </div>
                
                <div class="form-group">
                    <label>Name:</label>
                    <input type="text" name="studname" id="studname" value="{name}">
                </div>
                
                <div class="form-group">
                    <label>Address:</label>
                    <input type="text" name="studadd" id="studadd" value="{address}">
                </div>
                
                <div class="form-group">
                    <label>Gender:</label>
                    <input type="text" name="studgender" id="studgender" value="{gender}">
                </div>
                
                <div class="form-group">
                    <label>Course:</label>
                    <input type="text" name="studcrs" id="studcrs" value="{course}">
                </div>
                
                <div class="form-group">
                    <label>Year Level:</label>
                    <input type="text" name="yrlvl" id="yrlvl" value="{year}">
                </div>
                
                <input type="submit" value="Insert" onclick="setAction('insert')">
                <input type="submit" value="Update" onclick="setAction('update')">
                <input type="submit" value="Delete" onclick="setAction('delete')">
            </form>
    """)
    
    # Get subject info if a subject is selected
    subject_info = None
    if selected_subject_id:
        cursor.execute("SELECT subjid, subjcode, subjdesc FROM subjects WHERE subjid = %s", (selected_subject_id,))
        subject_info = cursor.fetchone()
        
        # Proactively check for schedule conflict when both student and subject are selected
        if student_id and subject_info and not schedule_conflict:
            # Only check if not already enrolled
            is_already_enrolled = any(subj[0] == int(selected_subject_id) for subj in enrolled_subjects)
            if not is_already_enrolled:
                conflict = check_schedule_conflict(cursor, student_id, selected_subject_id)
                if conflict:
                    schedule_conflict = conflict
    
    # Display schedule conflict warning if exists
    if schedule_conflict:
        print(f"""
            <div class="conflict-warning">
                Schedule conflict with {html.escape(schedule_conflict)}
            </div>
        """)
    
    # Display enrollment box only when both student and subject are selected
    if student_id and subject_info:
        # Check if student is already enrolled in this subject
        subj_id, subj_code, subj_desc = subject_info
        is_already_enrolled = any(subj[0] == int(selected_subject_id) for subj in enrolled_subjects)
        
        # Only show enroll button if not already enrolled AND no schedule conflict
        if not is_already_enrolled and not schedule_conflict:
            # Student is not enrolled and no conflict - show enroll button
            print(f"""
            <div class="enroll-box">
                <form action="student.py" method="post">
                    <input type="hidden" name="action" value="enroll">
                    <input type="hidden" name="student_id" value="{student_id}">
                    <input type="hidden" name="selected_subject_id" value="{selected_subject_id}">
                    <input type="submit" class="enroll-button" value="Enroll Student ID: {student_id} to Subject ID: {subj_id}">
                </form>
            </div>
        """)
    # Don't display any enrollment box if student or subject is not selected
    
    # Display drop box if student has enrolled subjects (initially hidden)
    if student_id and enrolled_subjects:
        print(f"""
            <div class="enroll-box" id="drop-box" style="background: #ffebee; border-color: #f44336; display: none;">
                <form action="student.py" method="get">
                    <input type="submit" id="drop-button" class="drop-button" value="Drop Subject" onclick="event.preventDefault(); dropSubject();" style="width: 100%; padding: 10px; font-size: 14px; background: #f44336; color: white; border: none; cursor: pointer;">
                </form>
            </div>
        """)
    
    print(f"""
        </div>
        
        <div class="table-section">
            <h3>Students Table for: {current_database}</h3>
            <table>
                <tr>
                    <th>ID</th>
                    <th>Name</th>
                    <th>Address</th>
                    <th>Gender</th>
                    <th>Course</th>
                    <th>Year</th>
                    <th>Total Units</th>
                </tr>
    """)
    
    for student in students:
        sid, sname, sadd, sgender, scourse, syear, tunits = student
        print(f"""
                <tr onclick="fillStudentForm('{sid}', '{html.escape(str(sname))}', '{html.escape(str(sadd))}', '{html.escape(str(sgender))}', '{html.escape(str(scourse))}', '{html.escape(str(syear))}')">
                    <td>{sid}</td>
                    <td>{html.escape(str(sname))}</td>
                    <td>{html.escape(str(sadd))}</td>
                    <td>{html.escape(str(sgender))}</td>
                    <td>{html.escape(str(scourse))}</td>
                    <td>{html.escape(str(syear))}</td>
                    <td>{tunits}</td>
                </tr>
        """)
    
    if not students:
        print('<tr><td colspan="7" style="text-align:center;">No students found</td></tr>')
    
    print(f"""
            </table>
            
            <h3>Enrolled Subjects</h3>
            <table id="enrolled-subjects-table">
                <tr>
                    <th>Subject ID</th>
                    <th>Code</th>
                    <th>Description</th>
                    <th>Units</th>
                    <th>Schedule</th>
                </tr>
    """)
    
    if student_id and enrolled_subjects:
        for subj in enrolled_subjects:
            subj_id, code, desc, units, sched = subj
            print(f"""
                <tr onclick="selectSubjectToDrop('{subj_id}', '{html.escape(str(code))}', '{html.escape(str(desc))}')" style="cursor: pointer;">
                    <td>{subj_id}</td>
                    <td>{html.escape(str(code))}</td>
                    <td>{html.escape(str(desc))}</td>
                    <td>{units}</td>
                    <td>{html.escape(str(sched))}</td>
                </tr>
            """)
    elif student_id:
        print(f'<tr><td colspan="5" style="text-align:center;">No subjects enrolled</td></tr>')
    else:
        print('<tr><td colspan="5" style="text-align:center;">No student selected</td></tr>')
    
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