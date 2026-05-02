import templates
from fastapi import FastAPI, HTTPException, Depends, Request, Form
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from fastapi.staticfiles import StaticFiles
from sqlalchemy import create_engine, Column, Integer, String, ForeignKey, Date, Time, and_, or_, DateTime
from sqlalchemy.ext.declarative import declarative_base
from sqlalchemy.orm import sessionmaker, Session, synonym
from datetime import datetime, time, timedelta
import hashlib
import os
import pytz
from datetime import datetime
from apscheduler.schedulers.background import BackgroundScheduler

# -------------------- DATABASE (MySQL) --------------------
DATABASE_URL = "mysql+pymysql://root:3377@127.0.0.1:3306/roombooking"

engine = create_engine(DATABASE_URL, pool_pre_ping=True)
SessionLocal = sessionmaker(bind=engine)
Base = declarative_base()


# 1. Ensure your templates variable is defined like this:
templates = Jinja2Templates(directory="templates")

# 2. Define the function
def datetimeformat(value, format="%H:%M"):
    if value is None:
        return ""
    return value.strftime(format)

# 3. Use .env.filters (Correct way to register)
templates.env.filters["datetimeformat"] = datetimeformat
# -------------------- HELPERS --------------------
def hash_password(password: str):
    if not password: return None
    return hashlib.sha256(password.encode()).hexdigest()


# For formatting chat timestamps in the template
def format_datetime(value, format="%H:%M"):
    if value is None: return ""
    return value.strftime(format)


# -------------------- MODELS --------------------
class Staff(Base):
    __tablename__ = "staff"
    id = Column(Integer, primary_key=True, index=True)
    username = Column(String(50), unique=True)
    _password = Column("password", String(255))
    institute_code = Column(String(50))
    # Upgrade: Staff now has a phone number
    phone_number = Column(String(20))

    @property
    def password(self): return self._password

    @password.setter
    def password(self, plain_text): self._password = hash_password(plain_text)

    password = synonym("_password", descriptor=password)


class Student(Base):
    __tablename__ = "students"
    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(100))
    date_of_joining = Column(Date)
    course_name = Column(String(100))
    phone_number = Column(String(20))
    username = Column(String(50), unique=True)
    password = Column(String(255))




class Room(Base):
    __tablename__ = "rooms"
    id = Column(Integer, primary_key=True, index=True)
    capacity = Column(Integer)
    ac = Column(String(3))


class Booking(Base):
    __tablename__ = "bookings"
    id = Column(Integer, primary_key=True, index=True)
    staff_id = Column(Integer, ForeignKey("staff.id"))
    room_id = Column(Integer, ForeignKey("rooms.id"))
    # Subject is now required
    subject = Column(String(100))
    date = Column(Date)
    start_time = Column(Time)
    end_time = Column(Time)


class BookingHistory(Base):
    __tablename__ = "booking_history"
    id = Column(Integer, primary_key=True)
    staff_id = Column(Integer)
    room_id = Column(Integer)
    count = Column(Integer, default=1)


class StudentReminder(Base):
    __tablename__ = "student_reminders"
    id = Column(Integer, primary_key=True)
    booking_id = Column(Integer)
    student_id = Column(Integer) # This links the reminder to a specific person
    staff_name = Column(String(100))
    subject = Column(String(100))
    message = Column(String(500))

# Upgrade: Model to store chat messages
class ClassMessage(Base):
    __tablename__ = "class_messages"
    id = Column(Integer, primary_key=True)
    booking_id = Column(Integer, ForeignKey("bookings.id"))
    user_id = Column(Integer)  # Either staff_id or student_id
    user_role = Column(String(10))  # 'staff' or 'student'
    message = Column(String(2000))
    timestamp = Column(DateTime, default=datetime.utcnow)


Base.metadata.create_all(bind=engine)

# -------------------- APP CONFIG --------------------
app = FastAPI()
templates = Jinja2Templates(directory="templates")
templates.env.filters["datetimeformat"] = format_datetime

if not os.path.exists("static"):
    os.makedirs("static")
app.mount("/static", StaticFiles(directory="static"), name="static")


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


# -------------------- CLEANUP TASK --------------------
def cleanup_expired_bookings():
    db = SessionLocal()
    try:
        now = datetime.now()
        db.query(Booking).filter(
            or_(Booking.date < now.date(),
                and_(Booking.date == now.date(), Booking.end_time < now.time()))
        ).delete(synchronize_session=False)
        db.commit()
    except Exception as e:
        print(f"Cleanup Error: {e}")
    finally:
        db.close()


scheduler = BackgroundScheduler()
scheduler.add_job(cleanup_expired_bookings, 'interval', minutes=1)
scheduler.start()


# -------------------- AUTH ROUTES --------------------

@app.get("/", response_class=HTMLResponse)
def index(request: Request):
    return templates.TemplateResponse(request=request, name="index.html", context={})


@app.get("/login/staff", response_class=HTMLResponse)
def login_staff_ui(request: Request):
    return templates.TemplateResponse(request=request, name="login_staff.html", context={})


@app.get("/login/student", response_class=HTMLResponse)
def login_student_ui(request: Request):
    return templates.TemplateResponse(request=request, name="login_student.html", context={})


# UI for Staff Registration
@app.get("/register/staff", response_class=HTMLResponse)
def register_staff_ui(request: Request):
    return templates.TemplateResponse(request=request, name="register_staff.html", context={})


# Logic to handle Registration
@app.post("/register")
def register_staff(
        request: Request,  # Add this to capture the incoming request
        username: str = Form(...),
        phone_number: str = Form(...),
        password: str = Form(...),
        institute_code: str = Form(...),
        db: Session = Depends(get_db)
):
    # 1. Check if user exists
    existing_user = db.query(Staff).filter(Staff.username == username).first()

    if existing_user:
        # Pass the 'request' variable here!
        return templates.TemplateResponse(
            "login_staff.html",
            {
                "request": request,
                "error": "Username already exists. Please sign in or use a different name."
            }
        )

    # 2. If no conflict, create the user
    new_staff = Staff(
        username=username,
        phone_number=phone_number,
        password=password,
        institute_code=institute_code
    )

    try:
        db.add(new_staff)
        db.commit()
        # Redirect back to login UI with a success flag
        return RedirectResponse(url="/login/staff?success=true", status_code=303)
    except Exception as e:
        db.rollback()
        return templates.TemplateResponse(
            "login_staff.html",
            {"request": request, "error": "Database error. Try again later."}
        )


@app.post("/login_page")
def login_post(
        request: Request,
        username: str = Form(...),
        password: str = Form(...),
        role: str = Form(...),
        db: Session = Depends(get_db)
):
    if role == "staff":
        # Staff still uses encryption
        hashed_input = hash_password(password)
        user = db.query(Staff).filter(Staff.username == username).first()
        if user and user.password == hashed_input:
            return RedirectResponse(url=f"/dashboard/{user.id}", status_code=303)
        return templates.TemplateResponse(request=request, name="login_staff.html",
                                          context={"error": "Invalid Staff Credentials"})

    elif role == "student":
        # Student uses PLAIN TEXT comparison
        user = db.query(Student).filter(Student.username == username).first()

        # Compare 'password' (from form) directly with 'user.password' (from DB)
        if user and user.password == password:
            return RedirectResponse(url=f"/student_dashboard/{user.id}", status_code=303)

        return templates.TemplateResponse(request=request, name="login_student.html",
                                          context={"error": "Invalid Student Credentials"})

    return RedirectResponse(url="/", status_code=303)


# -------------------- DASHBOARDS --------------------

@app.get("/dashboard/{staff_id}", response_class=HTMLResponse)
def dashboard(request: Request, staff_id: int, db: Session = Depends(get_db)):
    user = db.query(Staff).filter(Staff.id == staff_id).first()
    if not user: return RedirectResponse(url="/")

    rooms = db.query(Room).all()
    now = datetime.now()
    room_list = []

    for room in rooms:
        curr = db.query(Booking).filter(Booking.room_id == room.id, Booking.date == now.date(),
                                        Booking.start_time <= now.time(), Booking.end_time > now.time()).first()
        upcoming = db.query(Booking).filter(Booking.room_id == room.id, Booking.date == now.date(),
                                            Booking.start_time > now.time()).order_by(Booking.start_time).first()

        info = {"id": room.id, "capacity": room.capacity, "ac": room.ac, "is_booked": False}
        if curr:
            s = db.query(Staff).filter(Staff.id == curr.staff_id).first()
            # Subject is now guaranteed
            info.update({"is_booked": True, "subject": curr.subject, "booked_by": s.username if s else "Unknown",
                         "free_at": curr.end_time.strftime("%H:%M")})
        elif upcoming:
            s = db.query(Staff).filter(Staff.id == upcoming.staff_id).first()
            # Subject is now guaranteed
            info.update({"upcoming_subject": upcoming.subject, "upcoming_staff": s.username if s else "Unknown",
                         "upcoming_time": upcoming.start_time.strftime("%H:%M")})
        room_list.append(info)

    rec = db.query(BookingHistory).filter_by(staff_id=staff_id).order_by(BookingHistory.count.desc()).first()
    return templates.TemplateResponse(
        request=request, name="dashboard.html",
        context={"rooms": room_list, "staff_id": staff_id, "username": user.username,
                 "recommended": rec.room_id if rec else None, "error": request.query_params.get("error")}
    )


@app.get("/student_dashboard/{student_id}", response_class=HTMLResponse)
def student_dashboard(request: Request, student_id: int, db: Session = Depends(get_db)):
    student = db.query(Student).filter(Student.id == student_id).first()
    if not student:
        return RedirectResponse(url="/")

    now = datetime.now()
    current_date = now.date()
    current_time = now.time()

    personal_reminders = db.query(StudentReminder).filter(
        StudentReminder.student_id == student_id
    ).all()

    display_reminders = []
    class_list = []

    for reminder in personal_reminders:
        booking = db.query(Booking).filter(
            Booking.id == reminder.booking_id,
            Booking.date == current_date
        ).first()

        if booking:
            # --- NOTIFICATION LOGIC ---
            # If the class hasn't ended yet, we show a notification
            if current_time < booking.end_time:
                # Check if the class has already started
                if current_time >= booking.start_time:
                    # CHANGE THE MESSAGE DYNAMICALLY
                    reminder.message = f"⚠️ Your class for {booking.subject} has already started! Hurry up!"
                else:
                    # KEEP THE ORIGINAL MESSAGE
                    reminder.message = f"Reminder: Class for {booking.subject} is starting soon!"

                display_reminders.append(reminder)

            # --- SCHEDULED CLASS LOGIC ---
            if current_time < booking.end_time:
                staff_owner = db.query(Staff).filter(Staff.id == booking.staff_id).first()
                class_list.append({
                    "booking_id": booking.id,
                    "subject": booking.subject,
                    "staff_name": staff_owner.username if staff_owner else "Faculty",
                    "room_id": booking.room_id,
                    "start": booking.start_time.strftime("%H:%M"),
                    "end": booking.end_time.strftime("%H:%M")
                })

    return templates.TemplateResponse(
        request,
        "student.html",
        {
            "request": request,
            "student": student,
            "classes": class_list,
            "student_id": student_id,
            "reminders": display_reminders
        }
    )
# -------------------- OPERATIONS --------------------

@app.post("/book_ui")
def book_room(
        staff_id: int = Form(...),
        room_id: int = Form(...),
        date: str = Form(...),
        start_time: str = Form(...),
        end_time: str = Form(...),
        subject: str = Form(...),
        db: Session = Depends(get_db)
):
    if not subject.strip():
        return RedirectResponse(url=f"/dashboard/{staff_id}?error=Class Subject is required", status_code=303)

    d_obj = datetime.strptime(date, "%Y-%m-%d").date()
    s_obj = datetime.strptime(start_time, "%H:%M").time()
    e_obj = datetime.strptime(end_time, "%H:%M").time()

    # 1. Look for the conflicting booking
    conflict = db.query(Booking).filter(
        Booking.room_id == room_id,
        Booking.date == d_obj,
        Booking.start_time < e_obj,
        Booking.end_time > s_obj
    ).first()

    # 2. If a conflict exists, format the detailed error message
    if conflict:
        # Format the time nicely (e.g., 14:30)
        free_at = conflict.end_time.strftime("%H:%M")
        error_msg = f"Room is already booked at that time and will be free at {free_at}"

        return RedirectResponse(
            url=f"/dashboard/{staff_id}?error={error_msg}",
            status_code=303
        )

    # 3. If no conflict, proceed with booking
    db.add(Booking(
        staff_id=staff_id,
        room_id=room_id,
        subject=subject,
        date=d_obj,
        start_time=s_obj,
        end_time=e_obj
    ))

    # Update history for recommendations
    h = db.query(BookingHistory).filter_by(staff_id=staff_id, room_id=room_id).first()
    if h:
        h.count += 1
    else:
        db.add(BookingHistory(staff_id=staff_id, room_id=room_id))

    db.commit()
    return RedirectResponse(url=f"/dashboard/{staff_id}", status_code=303)

@app.get("/schedule/{staff_id}", response_class=HTMLResponse)
def schedule_page(request: Request, staff_id: int, filter: str = "week", db: Session = Depends(get_db)):
    now = datetime.now()
    staff = db.query(Staff).filter(Staff.id == staff_id).first()
    students = db.query(Student).all()

    query = db.query(Booking).filter(Booking.staff_id == staff_id)
    if filter == "24h":
        query = query.filter(Booking.date >= (now - timedelta(days=1)).date())
    elif filter == "week":
        query = query.filter(Booking.date >= (now - timedelta(weeks=1)).date())
    elif filter == "month":
        query = query.filter(Booking.date >= (now - timedelta(days=30)).date())

    bookings = query.order_by(Booking.date.desc(), Booking.start_time.desc()).all()
    results = []
    for b in bookings:
        is_past = b.date < now.date() or (b.date == now.date() and b.end_time < now.time())
        results.append({
            "id": b.id,
            "room_id": b.room_id,
            # Subject guaranteed
            "subject": b.subject,
            "date": b.date,
            "start": b.start_time.strftime("%H:%M"),
            "end": b.end_time.strftime("%H:%M"),
            "is_past": is_past
        })

    return templates.TemplateResponse(
        request=request, name="schedule.html",
        context={"bookings": results, "staff_id": staff_id, "current_filter": filter, "students": students}
    )


@app.post("/cancel_booking/{booking_id}")
def cancel_booking(booking_id: int, staff_id: int = Form(...), db: Session = Depends(get_db)):
    db.query(Booking).filter(Booking.id == booking_id, Booking.staff_id == staff_id).delete()
    db.commit()
    return RedirectResponse(url=f"/schedule/{staff_id}", status_code=303)


@app.get("/init_rooms")
def init_rooms(db: Session = Depends(get_db)):
    if db.query(Room).count() == 0:
        for i in range(1, 11): db.add(Room(capacity=20 + (i * 5), ac="Yes" if i % 2 == 0 else "No"))
        db.commit()
    return "Rooms Initialized"

# Route to show the Change Password UI
@app.get("/change_password/student", response_class=HTMLResponse)
def change_password_ui(request: Request):
    # Ensure the request object is passed in the context
    return templates.TemplateResponse(
        name="change_password_student.html",
        context={"request": request}
    )


# -------------------- REMINDERS --------------------


from fastapi import Form
from typing import List

from typing import List  # Ensure this is imported at the top


@app.post("/send_custom_reminder")
def send_custom_reminder(
        staff_id: int = Form(...),
        booking_id: int = Form(...),  # Capture the specific booking ID
        subject: str = Form(...),
        selected_students: List[int] = Form([]),
        db: Session = Depends(get_db)
):
    staff = db.query(Staff).filter(Staff.id == staff_id).first()

    for s_id in selected_students:
        new_reminder = StudentReminder(
            student_id=int(s_id),
            booking_id=booking_id,  # Link it to the specific class
            staff_name=staff.username if staff else "Faculty",
            subject=subject,
            message=f"Reminder: Class for {subject} is starting soon!"
        )
        db.add(new_reminder)

    db.commit()
    return RedirectResponse(url=f"/schedule/{staff_id}?msg=Reminders sent", status_code=303)
# -------------------- CHAT OPERATIONS (NEW) --------------------

@app.get("/class_room/{booking_id}", response_class=HTMLResponse)
def get_class_room(request: Request, booking_id: int, db: Session = Depends(get_db)):
    current_user_id = int(request.query_params.get("user_id", -1))
    user_role = request.query_params.get("role", "unknown")

    booking = db.query(Booking).filter(Booking.id == booking_id).first()
    if not booking:
        return RedirectResponse(url="/")

    # --- NEW SECURITY GATEKEEPER ---
    if user_role == 'student':
        # Check if this student received a reminder for this specific subject
        is_invited = db.query(StudentReminder).filter(
            StudentReminder.student_id == current_user_id,
            StudentReminder.subject == booking.subject
        ).first()

        if not is_invited:
            # Kick unauthorized students back to dashboard with an error
            return RedirectResponse(
                url=f"/student_dashboard/{current_user_id}?error=You are not invited to this class",
                status_code=303
            )
    # -------------------------------

    staff = db.query(Staff).filter(Staff.id == booking.staff_id).first()

    # Fetch messages for this booking
    messages_raw = db.query(ClassMessage).filter(ClassMessage.booking_id == booking_id).order_by(
        ClassMessage.timestamp.asc()).all()

    formatted_messages = []
    for msg in messages_raw:
        sender_name = "Unknown"
        if msg.user_role == 'staff':
            sender = db.query(Staff).filter(Staff.id == msg.user_id).first()
            sender_name = sender.username if sender else "Staff"
        else:
            sender = db.query(Student).filter(Student.id == msg.user_id).first()
            sender_name = sender.name if sender else "Student"

        formatted_messages.append({
            "user_id": msg.user_id,
            "sender_name": sender_name,
            "role": msg.user_role,
            "message": msg.message,
            "timestamp": msg.timestamp
        })

    return_url = f"/student_dashboard/{current_user_id}" if user_role == 'student' else f"/schedule/{current_user_id}"

    return templates.TemplateResponse(
        request=request,
        name="class_room.html",
        context={
            "booking": booking,
            "staff": staff,
            "messages": formatted_messages,
            "current_user_id": current_user_id,
            "user_role": user_role,
            "return_url": return_url
        }
    )



from datetime import datetime
import pytz  # Ensure you have run: pip install pytz


@app.post("/post_chat_message/{booking_id}")
def post_chat_message(
        booking_id: int,
        request: Request,
        message: str = Form(...),
        user_id: int = Form(...),
        user_role: str = Form(...),
        db: Session = Depends(get_db)
):
    # Basic validation
    if not message.strip():
        return RedirectResponse(
            url=f"/class_room/{booking_id}?user_id={user_id}&role={user_role}",
            status_code=303
        )

    # 1. Set the timezone to IST (India Standard Time)
    # Chennai and all of India use 'Asia/Kolkata'
    india_tz = pytz.timezone("Asia/Kolkata")

    # 2. Capture the current time in Chennai
    current_chennai_time = datetime.now(india_tz)

    # 3. Create the message with the India timestamp
    new_message = ClassMessage(
        booking_id=booking_id,
        user_id=user_id,
        user_role=user_role,
        message=message,
        timestamp=current_chennai_time
    )

    db.add(new_message)
    db.commit()

    return RedirectResponse(
        url=f"/class_room/{booking_id}?user_id={user_id}&role={user_role}",
        status_code=303
    )