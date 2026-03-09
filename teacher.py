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
teacher_id = form.getvalue("teacher_id", "")
name = html.escape(form.getvalue("tname", ""))
department = html.escape(form.getvalue("tdept", ""))
address = html.escape(form.getvalue("tadd", ""))
contact = html.escape(form.getvalue("tcontact", ""))
status = html.escape(form.getvalue("tstatus", ""))
selected_subject_id = form.getvalue("selected_subject_id", "")
unassign_subject_id = form.getvalue("unassign_subject_id", "")

def get_next_teacher_id(cursor):
    """Get the next available teacher ID (max existing + 1, starting from 3000)"""
    cursor.execute("SELECT MAX(TID) FROM teachers")
    result = cursor.fetchone()[0]
    return result + 1 if result else 3000

def create_mysql_user_teacher(teacher_id, teacher_name):
    """Create MySQL user for teacher with format: ID+name as username, AdDU+name as password"""
    username = f"{teacher_id}{teacher_name}"
    password = f"AdDU{teacher_name}"
    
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
        
        # TEACHER PRIVILEGES
        # Grant SELECT on all databases (read access)
        cursor.execute(f"GRANT SELECT ON *.* TO '{username}'@'localhost'")
        
        # Grant INSERT, UPDATE, DELETE on subjects table (can manage subjects)
        cursor.execute(f"GRANT INSERT, UPDATE, DELETE ON *.subjects TO '{username}'@'localhost'")
        
        # Grant INSERT, DELETE on enroll table (can enroll students, but not drop subjects)
        cursor.execute(f"GRANT INSERT ON *.enroll TO '{username}'@'localhost'")
        
        # Grant INSERT, DELETE on assign table (can assign themselves to subjects)
        cursor.execute(f"GRANT INSERT, DELETE ON *.assign TO '{username}'@'localhost'")
        
        # Grant DELETE on students table (can delete students)
        cursor.execute(f"GRANT DELETE ON *.students TO '{username}'@'localhost'")
        
        cursor.execute("FLUSH PRIVILEGES")
        
        admin_conn.commit()
        admin_conn.close()
    except Exception as e:
        pass  # Silently fail if user creation fails

def revoke_mysql_user_teacher(teacher_id, teacher_name, database):
    """Revoke teacher's access to this database. Drop user entirely if no other databases remain."""
    username = f"{teacher_id}{teacher_name}"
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

        # Check if teacher still exists in any other school database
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
                check_cursor.execute("SELECT TID FROM teachers WHERE TID = %s", (teacher_id,))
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

def reindex_teachers(cursor):
    """Reindex teacher IDs to maintain sequential order from 3000"""
    cursor.execute("SELECT TID, TName, TDept, TAdd, TContact, TStatus FROM teachers ORDER BY TID")
    teachers = cursor.fetchall()
    
    if not teachers:
        cursor.execute("DELETE FROM assign")
        return
    
    needs_reindex = False
    expected_id = 3000
    for teacher in teachers:
        if teacher[0] != expected_id:
            needs_reindex = True
            break
        expected_id += 1
    
    if not needs_reindex:
        return
    
    cursor.execute("SET FOREIGN_KEY_CHECKS = 0")
    
    cursor.execute("""
        CREATE TEMPORARY TABLE temp_teachers (
            TID INT PRIMARY KEY,
            TName TEXT,
            TDept TEXT,
            TAdd TEXT,
            TContact TEXT,
            TStatus TEXT
        )
    """)
    
    cursor.execute("CREATE TEMPORARY TABLE temp_assign AS SELECT * FROM assign WHERE 1=0")
    
    id_mapping = {}
    new_id = 3000
    for teacher in teachers:
        old_id = teacher[0]
        id_mapping[old_id] = new_id
        cursor.execute(
            "INSERT INTO temp_teachers VALUES (%s, %s, %s, %s, %s, %s)",
            (new_id, teacher[1], teacher[2], teacher[3], teacher[4], teacher[5])
        )
        new_id += 1
    
    cursor.execute("SELECT SubjID, TID FROM assign")
    assignments = cursor.fetchall()
    for assign in assignments:
        subj_id, old_tid = assign
        if old_tid in id_mapping:
            cursor.execute(
                "INSERT INTO temp_assign (SubjID, TID) VALUES (%s, %s)",
                (subj_id, id_mapping[old_tid])
            )
    
    cursor.execute("DELETE FROM assign")
    cursor.execute("DELETE FROM teachers")
    
    cursor.execute("INSERT INTO teachers SELECT * FROM temp_teachers")
    cursor.execute("INSERT INTO assign SELECT * FROM temp_assign")
    
    cursor.execute("DROP TEMPORARY TABLE temp_teachers")
    cursor.execute("DROP TEMPORARY TABLE temp_assign")
    
    cursor.execute("SET FOREIGN_KEY_CHECKS = 1")

def check_teacher_schedule_conflict(cursor, teacher_id, new_subject_id):
    """Check if the new subject schedule conflicts with teacher's assigned subjects"""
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
            SELECT s.subjsched, s.subjcode
            FROM subjects s
            JOIN assign a ON s.subjid = a.SubjID
            WHERE a.TID = %s
        """, (teacher_id,))
        assigned = cursor.fetchall()
        for (assigned_schedule, assigned_code) in assigned:
            if assigned_schedule and assigned_schedule.strip() == new_schedule.strip():
                return f"{assigned_code} ({assigned_schedule})"
        return None
    
    # Format like "MWF 08:20-09:20"
    new_days = new_parts[0]
    try:
        new_start, new_end = new_parts[1].split('-')
        new_start = new_start.replace(':', '')
        new_end = new_end.replace(':', '')
    except:
        return None
    
    # Get all assigned subjects for this teacher
    cursor.execute("""
        SELECT s.subjsched, s.subjcode
        FROM subjects s
        JOIN assign a ON s.subjid = a.SubjID
        WHERE a.TID = %s
    """, (teacher_id,))
    
    assigned = cursor.fetchall()
    
    for (assigned_schedule, assigned_code) in assigned:
        if not assigned_schedule or assigned_schedule.strip() == "":
            continue
        
        assigned_parts = assigned_schedule.strip().split()
        if len(assigned_parts) < 2:
            continue
        
        assigned_days = assigned_parts[0]
        try:
            assigned_start, assigned_end = assigned_parts[1].split('-')
            assigned_start = assigned_start.replace(':', '')
            assigned_end = assigned_end.replace(':', '')
        except:
            continue
        
        # Check if there's any day overlap
        day_overlap = any(day in assigned_days for day in new_days)
        
        if day_overlap:
            # Check if time ranges overlap
            if not (new_end <= assigned_start or new_start >= assigned_end):
                return f"{assigned_code} ({assigned_schedule})"  # Conflict found
    
    return None  # No conflict

def check_subject_already_assigned(cursor, subject_id):
    """Check if subject is already assigned to another teacher, returns display string"""
    cursor.execute("""
        SELECT t.TID, t.TName FROM assign a
        JOIN teachers t ON a.TID = t.TID
        WHERE a.SubjID = %s
    """, (subject_id,))
    result = cursor.fetchone()
    if result:
        tid, tname = result
        return f"Teacher {tid} - {tname}"
    return None

try:
    conn = mysql.connector.connect(
        host="localhost",
        user="root",
        password="root",
        database=current_database  # Use session database
    )
    cursor = conn.cursor()
    
    schedule_conflict = None
    already_assigned_to = None
    
    if action == "insert" and name and department and address and contact and status:
        # ONLY ROOT CAN INSERT TEACHERS
        if user_role != "root":
            print("<script>alert('Access Denied: Only admin can add teachers'); window.location.href='teacher.py';</script>")
            conn.close()
            exit()
        
        next_id = get_next_teacher_id(cursor)
        cursor.execute(
            "INSERT INTO teachers (TID, TName, TDept, TAdd, TContact, TStatus) VALUES (%s, %s, %s, %s, %s, %s)",
            (next_id, name, department, address, contact, status)
        )
        conn.commit()
        
        # CREATE MYSQL USER FOR THIS TEACHER
        create_mysql_user_teacher(next_id, name)
        
        teacher_id = ""
        name = department = address = contact = status = ""
        
    elif action == "update" and teacher_id and name and department and address and contact and status:
        # ONLY ROOT CAN UPDATE TEACHERS
        if user_role != "root":
            print("<script>alert('Access Denied: Only admin can update teachers'); window.location.href='teacher.py';</script>")
            conn.close()
            exit()
        cursor.execute(
            "UPDATE teachers SET TName=%s, TDept=%s, TAdd=%s, TContact=%s, TStatus=%s WHERE TID=%s",
            (name, department, address, contact, status, teacher_id)
        )
        conn.commit()
        teacher_id = ""
        name = department = address = contact = status = ""
        
    elif action == "delete" and teacher_id:
        # ONLY ROOT CAN DELETE TEACHERS
        if user_role != "root":
            print("<script>alert('Access Denied: Only admin can delete teachers'); window.location.href='teacher.py';</script>")
            conn.close()
            exit()
        # Get teacher name before deleting (needed to drop MySQL user)
        cursor.execute("SELECT TName FROM teachers WHERE TID=%s", (teacher_id,))
        teach_row = cursor.fetchone()
        teach_name_to_drop = teach_row[0] if teach_row else None
        cursor.execute("DELETE FROM assign WHERE TID=%s", (teacher_id,))
        cursor.execute("DELETE FROM teachers WHERE TID=%s", (teacher_id,))
        conn.commit()
        # REVOKE MYSQL USER ACCESS FOR THIS TEACHER
        if teach_name_to_drop:
            revoke_mysql_user_teacher(teacher_id, teach_name_to_drop, current_database)
        teacher_id = ""
        name = department = address = contact = status = ""
    
    elif action == "assign" and teacher_id and selected_subject_id:
        # Check both types of conflicts
        existing_teacher = check_subject_already_assigned(cursor, selected_subject_id)
        if existing_teacher:
            # Check if it's assigned to THIS teacher already (they'd be in assigned_subjects, not a conflict)
            cursor.execute("SELECT TID FROM assign WHERE SubjID = %s AND TID = %s", (selected_subject_id, teacher_id))
            if not cursor.fetchone():
                already_assigned_to = existing_teacher
        
        conflict = check_teacher_schedule_conflict(cursor, teacher_id, selected_subject_id)
        if conflict:
            schedule_conflict = conflict
        
        # Only assign if no conflicts exist
        if not already_assigned_to and not schedule_conflict:
            try:
                cursor.execute("SELECT TID FROM teachers WHERE TID = %s", (teacher_id,))
                if cursor.fetchone():
                    cursor.execute("SELECT subjid FROM subjects WHERE subjid = %s", (selected_subject_id,))
                    if cursor.fetchone():
                        cursor.execute("INSERT INTO assign (SubjID, TID) VALUES (%s, %s)", (selected_subject_id, teacher_id))
                        conn.commit()
            except mysql.connector.IntegrityError:
                pass  # Already assigned
    
    elif action == "unassign" and teacher_id and unassign_subject_id:
        cursor.execute("DELETE FROM assign WHERE TID=%s AND SubjID=%s", (teacher_id, unassign_subject_id))
        conn.commit()
    
    # Check for conflicts when a teacher and subject are selected (even if not assigning yet)
    if teacher_id and selected_subject_id and action != "assign":
        # Check if subject is already assigned to any OTHER teacher
        existing_teacher = check_subject_already_assigned(cursor, selected_subject_id)
        if existing_teacher:
            cursor.execute("SELECT TID FROM assign WHERE SubjID = %s AND TID = %s", (selected_subject_id, teacher_id))
            if not cursor.fetchone():
                already_assigned_to = existing_teacher
        
        # Also check for schedule conflict (independent of subject assignment)
        conflict = check_teacher_schedule_conflict(cursor, teacher_id, selected_subject_id)
        if conflict:
            schedule_conflict = conflict
    
    # Get all teachers with their subject count and total units
    cursor.execute("""
        SELECT t.TID, t.TName, t.TDept, t.TContact, t.TStatus,
               COUNT(a.SubjID) as num_subjects,
               COALESCE(SUM(s.subjunits), 0) as total_units
        FROM teachers t
        LEFT JOIN assign a ON t.TID = a.TID
        LEFT JOIN subjects s ON a.SubjID = s.subjid
        GROUP BY t.TID, t.TName, t.TDept, t.TContact, t.TStatus
        ORDER BY t.TID
    """)
    teachers = cursor.fetchall()
    
    if not teacher_id:
        next_teacher_id = get_next_teacher_id(cursor)
    else:
        next_teacher_id = teacher_id
    
    # Get assigned subjects for selected teacher
    assigned_subjects = []
    if teacher_id:
        cursor.execute("""
            SELECT s.subjid, s.subjcode, s.subjdesc, s.subjunits, s.subjsched
            FROM subjects s
            JOIN assign a ON s.subjid = a.SubjID
            WHERE a.TID = %s
            ORDER BY s.subjid
        """, (teacher_id,))
        assigned_subjects = cursor.fetchall()
    
    # Get current teacher data for form
    teacher_data = None
    if teacher_id:
        cursor.execute("""
            SELECT TName, TDept, TAdd, TContact, TStatus
            FROM teachers 
            WHERE TID = %s
        """, (teacher_id,))
        result = cursor.fetchone()
        if result:
            teacher_data = result
            name, department, address, contact, status = result
    
    print(f"""
<!DOCTYPE html>
<html>
<head>
    <title>Teacher Management</title>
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
        .assign-box {{
            background: #e8f5e9;
            border: 2px solid #4caf50;
            padding: 10px;
            margin-top: 10px;
            text-align: center;
        }}
        .assign-button {{
            background: #4caf50;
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
        function fillTeacherForm(id, name, dept, contact, status) {{
            document.getElementById("teacher_id").value = id;
            document.getElementById("tname").value = name;
            document.getElementById("tdept").value = dept;
            document.getElementById("tcontact").value = contact;
            document.getElementById("tstatus").value = status;
            
            // Update navigation links
            document.getElementById("students-link").href = 'student.py?teacher_id=' + id;
            document.getElementById("subjects-link").href = 'subject.py?teacher_id=' + id;
            
            // Preserve selected_subject_id if present in the current URL
            var urlParams = new URLSearchParams(window.location.search);
            var selectedSubject = urlParams.get('selected_subject_id') || document.getElementById("selected_subject_id").value;
            var url = 'teacher.py?teacher_id=' + id;
            if (selectedSubject) url += '&selected_subject_id=' + selectedSubject;
            window.location.href = url;
        }}
        
        function setAction(actionType) {{
            document.getElementById("action").value = actionType;
        }}
        
        var selectedSubjectToUnassign = null;
        
        function selectSubjectToUnassign(subjectId, code, desc) {{
            var rows = document.querySelectorAll('#assigned-subjects-table tr');
            rows.forEach(function(row) {{
                row.style.backgroundColor = '';
            }});
            
            selectedSubjectToUnassign = subjectId;
            event.currentTarget.style.backgroundColor = '#ffcccc';
            
            var unassignBox = document.getElementById('unassign-box');
            var unassignButton = document.getElementById('unassign-button');
            var teacherId = document.getElementById('teacher_id').value;
            unassignButton.value = 'Unassign Subject ID: ' + subjectId + ' from Teacher ID: ' + teacherId;
            unassignBox.style.display = 'block';
        }}
        
        function unassignSubject() {{
            if (selectedSubjectToUnassign) {{
                var teacherId = document.getElementById('teacher_id').value;
                window.location.href = 'teacher.py?action=unassign&teacher_id=' + teacherId + '&unassign_subject_id=' + selectedSubjectToUnassign;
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
        <a href="student.py" id="students-link">Students</a>
        <a href="subject.py" id="subjects-link">Subjects</a>
        <a href="teacher.py" class="active">Teachers</a>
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
            <h3>Teacher Form</h3>
            <form action="teacher.py" method="post">
                <input type="hidden" name="action" id="action">
                <input type="hidden" name="teacher_id" id="teacher_id" value="{teacher_id}">
                <input type="hidden" name="selected_subject_id" id="selected_subject_id" value="{selected_subject_id}">
                
                <div class="form-group">
                    <label>ID:</label>
                    <div class="info-text">{next_teacher_id}</div>
                </div>
                
                <div class="form-group">
                    <label>Name:</label>
                    <input type="text" name="tname" id="tname" value="{name}">
                </div>
                
                <div class="form-group">
                    <label>Department:</label>
                    <input type="text" name="tdept" id="tdept" value="{department}">
                </div>
                
                <div class="form-group">
                    <label>Address:</label>
                    <input type="text" name="tadd" id="tadd" value="{address}">
                </div>
                
                <div class="form-group">
                    <label>Contact:</label>
                    <input type="text" name="tcontact" id="tcontact" value="{contact}">
                </div>
                
                <div class="form-group">
                    <label>Status:</label>
                    <input type="text" name="tstatus" id="tstatus" value="{status}">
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
    
    # Display warnings
    if already_assigned_to:
        print(f"""
            <div class="conflict-warning">
                Subject already assigned to {html.escape(str(already_assigned_to))}
            </div>
        """)
    if schedule_conflict:
        print(f"""
            <div class="conflict-warning">
                Schedule conflict with {html.escape(str(schedule_conflict))}
            </div>
        """)
    
    # Display assignment box only when both teacher and subject are selected
    if teacher_id and subject_info:
        subj_id, subj_code, subj_desc = subject_info
        is_already_assigned = any(subj[0] == int(selected_subject_id) for subj in assigned_subjects)
        
        # Only show assign button if not already assigned to this teacher AND not assigned to another teacher AND no schedule conflict
        if not is_already_assigned and not already_assigned_to and not schedule_conflict:
            print(f"""
            <div class="assign-box">
                <form action="teacher.py" method="post">
                    <input type="hidden" name="action" value="assign">
                    <input type="hidden" name="teacher_id" value="{teacher_id}">
                    <input type="hidden" name="selected_subject_id" value="{selected_subject_id}">
                    <input type="submit" class="assign-button" value="Assign Teacher ID: {teacher_id} to Subject ID: {subj_id}">
                </form>
            </div>
        """)
    
    # Display unassign box if teacher has assigned subjects (initially hidden)
    if teacher_id and assigned_subjects:
        print(f"""
            <div class="assign-box" id="unassign-box" style="background: #ffebee; border-color: #f44336; display: none;">
                <form action="teacher.py" method="get">
                    <input type="submit" id="unassign-button" value="Unassign Subject" onclick="event.preventDefault(); unassignSubject();" style="width: 100%; padding: 10px; font-size: 14px; background: #f44336; color: white; border: none; cursor: pointer;">
                </form>
            </div>
        """)
    
    print(f"""
        </div>
        
        <div class="table-section">
            <h3>Teachers Table for: {current_database}</h3>
            <table>
                <tr>
                    <th>ID</th>
                    <th>Name</th>
                    <th>Department</th>
                    <th>Contact</th>
                    <th>Status</th>
                    <th>#Subj</th>
                    <th>TotUnits</th>
                </tr>
    """)
    
    for teacher in teachers:
        tid, tname, tdept, tcontact, tstatus, num_subj, tot_units = teacher
        print(f"""
                <tr onclick="fillTeacherForm('{tid}', '{html.escape(str(tname))}', '{html.escape(str(tdept))}', '{html.escape(str(tcontact))}', '{html.escape(str(tstatus))}')">
                    <td>{tid}</td>
                    <td>{html.escape(str(tname))}</td>
                    <td>{html.escape(str(tdept))}</td>
                    <td>{html.escape(str(tcontact))}</td>
                    <td>{html.escape(str(tstatus))}</td>
                    <td>{num_subj}</td>
                    <td>{tot_units}</td>
                </tr>
        """)
    
    if not teachers:
        print('<tr><td colspan="7" style="text-align:center;">No teachers found</td></tr>')
    
    print(f"""
            </table>
            
            <h3>Assigned Subjects</h3>
            <table id="assigned-subjects-table">
                <tr>
                    <th>Subject ID</th>
                    <th>Code</th>
                    <th>Description</th>
                    <th>Units</th>
                    <th>Schedule</th>
                </tr>
    """)
    
    if teacher_id and assigned_subjects:
        for subj in assigned_subjects:
            subj_id, code, desc, units, sched = subj
            print(f"""
                <tr onclick="selectSubjectToUnassign('{subj_id}', '{html.escape(str(code))}', '{html.escape(str(desc))}')" style="cursor: pointer;">
                    <td>{subj_id}</td>
                    <td>{html.escape(str(code))}</td>
                    <td>{html.escape(str(desc))}</td>
                    <td>{units}</td>
                    <td>{html.escape(str(sched))}</td>
                </tr>
            """)
    elif teacher_id:
        print(f'<tr><td colspan="5" style="text-align:center;">No subjects assigned</td></tr>')
    else:
        print('<tr><td colspan="5" style="text-align:center;">No teacher selected</td></tr>')
    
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