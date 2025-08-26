from flask import Flask, render_template, request, jsonify, session, redirect, url_for, Blueprint
from flask.json.provider import JSONProvider
from pymongo import MongoClient
from bson import ObjectId
from datetime import datetime, timedelta, timezone
import hashlib
import re
import os
import random
import smtplib
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
from typing import Dict, List, Optional, Union
from werkzeug.utils import secure_filename
import uuid
import json
import threading
import time
from PIL import Image
import io
import base64
import cloudinary
import cloudinary.uploader
from cloudinary.utils import cloudinary_url
from flask_cors import CORS
import cloudinary.api
from config import config, ProductionConfig
from security_utils import SecurityUtils

class CustomJSONProvider(JSONProvider):
    """Custom JSON provider to handle MongoDB ObjectId and datetime objects"""
    
    def dumps(self, obj, **kwargs):
        return json.dumps(obj, default=self.default, **kwargs)
    
    def loads(self, s, object_hook=None, **kwargs):
        if object_hook is not None:
            return json.loads(s, object_hook=object_hook, **kwargs)
        return json.loads(s, **kwargs)
    
    def default(self, obj):
        """JSON serializer for objects not serializable by default json code"""
        if isinstance(obj, ObjectId):
            return str(obj)
        elif isinstance(obj, datetime):
            return obj.isoformat()
        elif hasattr(obj, '__dict__'):
            return obj.__dict__
        else:
            return str(obj)

# Initialize Flask app with configuration
app = Flask(__name__)

# Load configuration based on environment
config_name = os.environ.get('FLASK_ENV', 'production')
app.config.from_object(config[config_name])

# Validate configuration
try:
    ProductionConfig.validate_config()
except ValueError as e:
    exit(1)

app.json = CustomJSONProvider(app)

# Security middleware
@app.after_request
def add_security_headers(response):
    """Add security headers and SEO optimizations to all responses"""
    for header, value in app.config.get('SECURITY_HEADERS', {}).items():
        response.headers[header] = value
    
    # Add SEO-friendly cache control headers
    if 'text/html' in response.headers.get('Content-Type', ''):
        # Allow caching for static pages, no cache for dynamic content
        if request.path in ['/', '/about', '/search']:
            response.headers['Cache-Control'] = 'public, max-age=3600'
        else:
            response.headers['Cache-Control'] = 'no-cache, no-store, must-revalidate'
            response.headers['Pragma'] = 'no-cache'
            response.headers['Expires'] = '0'
    
    # Add SEO headers
    response.headers['X-Robots-Tag'] = 'index, follow'
    
    return response

# Enable CORS for frontend (adjust origin as needed)
CORS(app, supports_credentials=True, origins=["https://findnearpg.onrender.com", "http://localhost:3000"])

# Email configuration (for OTP delivery)
EMAIL_HOST = 'smtp.gmail.com'
EMAIL_PORT = 587
EMAIL_USER = app.config.get('EMAIL_USER', 'Findnearpg@gmail.com')
EMAIL_PASSWORD = app.config.get('EMAIL_PASSWORD')

# Custom Jinja2 filters
@app.template_filter('format_number')
def format_number(value):
    """Format number with commas for Indian numbering system"""
    try:
        return "{:,}".format(int(value))
    except (ValueError, TypeError):
        return str(value)

@app.template_filter('timeago')
def timeago(date):
    """Convert datetime to time ago format using Indian Standard Time"""
    if not date:
        return "Unknown"
    
    try:
        if isinstance(date, str):
            date = datetime.fromisoformat(date.replace('Z', '+00:00'))
        
        # Use Indian Standard Time (IST = UTC+5:30)
        now = datetime.now(get_ist_timezone())
        
        if date.tzinfo is None:
            date = date.replace(tzinfo=timezone.utc)
        
        # Convert UTC date to IST for comparison
        ist_date = convert_to_ist(date)
        diff = now - ist_date
        
        if diff.days > 365:
            years = diff.days // 365
            return f"{years} year{'s' if years > 1 else ''} ago"
        elif diff.days > 30:
            months = diff.days // 30
            return f"{months} month{'s' if months > 1 else ''} ago"
        elif diff.days > 0:
            return f"{diff.days} day{'s' if diff.days > 1 else ''} ago"
        elif diff.seconds > 3600:
            hours = diff.seconds // 3600
            return f"{hours} hour{'s' if hours > 1 else ''} ago"
        elif diff.seconds > 60:
            minutes = diff.seconds // 60
            return f"{minutes} minute{'s' if minutes > 1 else ''} ago"
        else:
            return "Just now"
    except:
        return "Unknown"

# Utility function for Indian Standard Time
def get_ist_timezone():
    """Get Indian Standard Time timezone (UTC+5:30)"""
    return timezone(timedelta(hours=5, minutes=30))

def convert_to_ist(dt):
    """Convert datetime to Indian Standard Time"""
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(get_ist_timezone())

def get_current_ist_time():
    """Get current time in Indian Standard Time"""
    return datetime.now(get_ist_timezone())

# MongoDB Atlas connection
connection_string = app.config.get('MONGODB_URI')

client = MongoClient(
    connection_string,
    maxPoolSize=50,
    minPoolSize=5,
    maxIdleTimeMS=30000,
    connectTimeoutMS=30000,
    serverSelectionTimeoutMS=10000,
    socketTimeoutMS=30000,
    retryWrites=True,
    retryReads=True,
    tls=True,
    tlsAllowInvalidCertificates=True,
    tlsAllowInvalidHostnames=True
)

# Initialize database and collections
db = client['findnearpg']
properties = db['properties']
owners = db['owners']
users = db['users']
contacts = db['contacts']
notifications = db['notifications']
subscriptions = db['subscriptions']
enquiries = db['enquiries']
reviews = db['reviews']
otp_codes = db['otp_codes']
ratings = db['ratings']
payments = db['payments']

# Add this after your MongoDB connection setup
db.owners.create_index([('email', 1)], unique=True)
db.owners.create_index([('phone', 1)], unique=True)
db.properties.create_index([('owner_id', 1)])
db.properties.create_index([('status', 1)])
db.subscriptions.create_index([('owner_id', 1)])
db.subscriptions.create_index([('status', 1)])
db.notifications.create_index([('owner_id', 1)])
db.notifications.create_index([('read', 1)])
db.enquiries.create_index([('property_id', 1)])
db.enquiries.create_index([('user_id', 1)])
db.reviews.create_index([('property_id', 1)])
db.reviews.create_index([('user_id', 1)])
db.otp_codes.create_index([('email', 1)], unique=True)
db.otp_codes.create_index([('expires', 1)])
db.payments.create_index([('owner_id', 1)])

# File upload configuration
UPLOAD_FOLDER = 'static/uploads'
ALLOWED_EXTENSIONS = {'png', 'jpg', 'jpeg', 'gif'}

app.config['UPLOAD_FOLDER'] = UPLOAD_FOLDER

# Ensure upload directories exist
os.makedirs(os.path.join(UPLOAD_FOLDER, 'properties'), exist_ok=True)
os.makedirs(os.path.join(UPLOAD_FOLDER, 'documents'), exist_ok=True)

def allowed_file(filename):
    """Check if file extension is allowed using security utilities"""
    is_valid, _ = SecurityUtils.validate_file_extension(filename)
    return is_valid

def check_db_connection():
    """Check if database connection is healthy"""
    try:
        client.admin.command('ping')
        return True
    except Exception as e:

        return False

def get_db_status():
    """Get database connection status"""
    try:
        client.admin.command('ping')
        return {
            "status": "connected", 
            "database": "MongoDB Atlas",
            "message": "Database connection is healthy"
        }
    except Exception as e:
        return {
            "status": "disconnected", 
            "database": "MongoDB Atlas",
            "message": f"Database connection failed: {str(e)}"
        }

def validate_owner_session(owner_id: str) -> bool:
    """Validate owner session (approval not required for dashboard access)"""
    try:
        return 'owner_id' in session and session['owner_id'] == owner_id
    except:
        return False

def check_subscription_status(owner_id: str) -> dict:
    """Check owner's subscription status"""
    try:
        # Look for active subscription (case-insensitive)
        subscription = subscriptions.find_one({
            "owner_id": ObjectId(owner_id), 
            "status": {"$in": ["active", "ACTIVE", "approved", "APPROVED"]}
        })
        
        if not subscription:
            return {
                "status": "inactive",
                "plan": "free", 
                "startDate": None,
                "endDate": None,
                "price": 0,
                "properties_allowed": 1,
                "active": False
            }
        
        # Check if subscription has expiry date
        expires = subscription.get('expires')
        
        if not expires:
            # If no expiry date, calculate it from duration_days
            duration_days = subscription.get('duration_days', 30)
            created_at = subscription.get('created_at', get_current_ist_time())
            
            # Ensure created_at is timezone-aware
            if created_at and created_at.tzinfo is None:
                created_at = created_at.replace(tzinfo=timezone.utc)
            
            expires = created_at + timedelta(days=duration_days)
            
            # Update the subscription with the calculated expiry date
            subscriptions.update_one(
                {"_id": subscription["_id"]},
                {"$set": {"expires": expires}}
            )
        
        # Check if subscription is still valid
        # Convert timezone-naive datetime to timezone-aware for comparison
        if expires and expires.tzinfo is None:
            expires = expires.replace(tzinfo=timezone.utc)
        
        is_valid = expires > get_current_ist_time()
        
        if is_valid:
            # Ensure created_at is timezone-aware
            created_at = subscription.get('created_at', get_current_ist_time())
            if created_at and created_at.tzinfo is None:
                created_at = created_at.replace(tzinfo=timezone.utc)
            
            return {
                "status": "active",
                "plan": subscription.get('plan', 'free'),
                "startDate": created_at,
                "endDate": expires,
                "price": subscription.get('amount', 0),
                "properties_allowed": subscription.get('properties_allowed', 1),
                "active": True
            }
        else:
            # Update expired subscription
            subscriptions.update_one(
                {"_id": subscription["_id"]},
                {"$set": {"status": "expired"}}
            )
            return {
                "status": "expired",
                "plan": "free",
                "startDate": None,
                "endDate": None,
                "price": 0,
                "properties_allowed": 1,
                "active": False
            }
    except Exception as e:

        return {
            "status": "inactive",
            "plan": "free",
            "startDate": None,
            "endDate": None,
            "price": 0,
            "properties_allowed": 1,
            "active": False
        }

def hash_password(password: str) -> str:
    """Hash password using SHA-256"""
    return hashlib.sha256(password.encode()).hexdigest()

def verify_password(plain_password: str, hashed_password: str) -> bool:
    """Verify password against hash"""
    return hash_password(plain_password) == hashed_password

def validate_email(email: str) -> bool:
    """Validate email format using security utilities"""
    is_valid, _ = SecurityUtils.validate_email(email)
    return is_valid

def validate_phone(phone: str) -> bool:
    """Validate phone number format using security utilities"""
    is_valid, _ = SecurityUtils.validate_phone(phone)
    return is_valid

def convert_object_ids(data):
    """Recursively convert ObjectId and datetime objects in nested data structures"""
    if isinstance(data, list):
        return [convert_object_ids(item) for item in data]
    elif isinstance(data, dict):
        result = {}
        for key, value in data.items():
            if isinstance(value, ObjectId):
                result[key] = str(value)
            elif isinstance(value, datetime):
                result[key] = value.isoformat()
            elif isinstance(value, (dict, list)):
                result[key] = convert_object_ids(value)
            else:
                result[key] = value
        return result
    elif isinstance(data, ObjectId):
        return str(data)
    elif isinstance(data, datetime):
        return data.isoformat()
    else:
        return data

def add_default_property_values(property_data: Dict) -> Dict:
    """Add default values for missing property fields"""
    defaults = {
        'meals_included': False,
        'attached_bathroom': False,
        'wifi': False,
        'ac': False,
        'parking': False,
        'laundry': False,
        'security': False,
        'gym': False,
        'cctv': False,
        'cleaning': False,
        'power_backup': False,
        'water_supply': False,
        'featured': False,
        'isfeatured': False,
        'featured_approved': False,
        'featured_requested': False,
        'amenities': [],
        'house_rules': [],
        'room_size': None,
        'floor': None,
        'image_urls': [],
        'average_rating': 0,
        'total_reviews': 0,
        'created_at': get_current_ist_time(),
        'updated_at': get_current_ist_time()
    }
    
    for key, value in defaults.items():
        if key not in property_data:
            property_data[key] = value
    
    return property_data

def send_email_otp(email: str, otp: str, purpose: str = "verification"):
    """Send OTP via email"""
    try:
        # Create message
        msg = MIMEMultipart()
        msg['From'] = EMAIL_USER
        msg['To'] = email
        msg['Subject'] = f"FindNearPg - {purpose.title()} OTP"
        
        # Email body
        body = f"""
        <html>
        <body style="font-family: Arial, sans-serif; line-height: 1.6; color: #333;">
            <div style="max-width: 600px; margin: 0 auto; padding: 20px; background-color: #f9f9f9;">
                <div style="background-color: #ffc107; padding: 20px; text-align: center; border-radius: 10px 10px 0 0;">
                    <h1 style="color: #000; margin: 0; font-size: 24px;">FindNearPg</h1>
                </div>
                
                <div style="background-color: white; padding: 30px; border-radius: 0 0 10px 10px;">
                    <h2 style="color: #333; margin-bottom: 20px;">Your OTP for {purpose.title()}</h2>
                    
                    <p style="font-size: 16px; margin-bottom: 20px;">
                        Hello! You requested an OTP for {purpose} on FindNearPg.
                    </p>
                    
                    <div style="background-color: #f8f9fa; padding: 20px; border-radius: 10px; text-align: center; margin: 20px 0;">
                        <h3 style="color: #ffc107; font-size: 32px; margin: 0; letter-spacing: 5px;">{otp}</h3>
                        <p style="color: #666; margin: 10px 0 0 0; font-size: 14px;">Enter this code to verify your account</p>
                    </div>
                    
                    <p style="font-size: 14px; color: #666; margin-top: 30px;">
                        <strong>Important:</strong>
                        <ul style="margin: 10px 0;">
                            <li>This OTP is valid for 10 minutes only</li>
                            <li>Do not share this OTP with anyone</li>
                            <li>If you didn't request this OTP, please ignore this email</li>
                        </ul>
                    </p>
                    
                    <div style="text-align: center; margin-top: 30px; padding-top: 20px; border-top: 1px solid #eee;">
                        <p style="color: #999; font-size: 12px;">
                            This is an automated message from FindNearPg. Please do not reply to this email.
                        </p>
                    </div>
                </div>
            </div>
        </body>
        </html>
        """
        
        msg.attach(MIMEText(body, 'html'))
        
        # Send email
        server = smtplib.SMTP(EMAIL_HOST, EMAIL_PORT)
        server.starttls()
        server.login(EMAIL_USER, EMAIL_PASSWORD)
        text = msg.as_string()
        server.sendmail(EMAIL_USER, email, text)
        server.quit()
        
        return True
    except Exception as e:

        return False

def filter_contact_info_by_subscription(owner_id: str, contact_data: dict) -> dict:
    """Filter contact information based on subscription status"""
    subscription = check_subscription_status(owner_id)
    
    if subscription["active"]:
        return contact_data
    else:
        # For free users, hide phone numbers and emails in messages
        filtered_data = contact_data.copy()
        
        # Remove or mask phone numbers and emails from message content
        message = filtered_data.get('message', '')
        
        # Regex patterns for phone and email
        phone_pattern = r'\b[6-9]\d{9}\b'
        email_pattern = r'\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b'
        
        # Replace with masked versions
        message = re.sub(phone_pattern, '*' * 10, message)
        message = re.sub(email_pattern, lambda m: '*' * len(m.group(0)), message)
        
        filtered_data['message'] = message
        
        return filtered_data

# ======================= STATIC ROUTES =======================
@app.after_request
def add_csp_header(response):
    csp = (
        # Scripts from your domain + CDNs + AdSense
        "script-src 'self' 'unsafe-inline' 'unsafe-eval' "
        "https://cdn.jsdelivr.net https://cdnjs.cloudflare.com "
        "https://pagead2.googlesyndication.com "
        "https://googleads.g.doubleclick.net "
        "https://tpc.googlesyndication.com "
        "https://www.googletagservices.com; "

        # Explicitly allow external <script src=""> elements
        "script-src-elem 'self' 'unsafe-inline' 'unsafe-eval' "
        "https://cdn.jsdelivr.net https://cdnjs.cloudflare.com "
        "https://pagead2.googlesyndication.com "
        "https://googleads.g.doubleclick.net "
        "https://tpc.googlesyndication.com "
        "https://www.googletagservices.com; "

        # Explicitly allow inline/on* attributes if needed
        "script-src-attr 'self' 'unsafe-inline'; "

        # Network/XHR connections
        "connect-src 'self' https://pagead2.googlesyndication.com https://googleads.g.doubleclick.net; "

        # Images (ads, tracking, logos, etc.)
        "img-src 'self' data: blob: https://pagead2.googlesyndication.com https://tpc.googlesyndication.com https://googleads.g.doubleclick.net; "

        # Frames/iframes (ads load inside iframes)
        "frame-src 'self' https://googleads.g.doubleclick.net https://tpc.googlesyndication.com https://pagead2.googlesyndication.com; "

        # Styles (Bootstrap, SweetAlert, Google Fonts)
        "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com https://cdn.jsdelivr.net https://cdnjs.cloudflare.com; "

        # Fonts
        "font-src 'self' https://fonts.gstatic.com https://cdn.jsdelivr.net;"
    )
    response.headers['Content-Security-Policy'] = csp
    return response

@app.route('/ads.txt')
def ads_txt():
    return (
        "google.com, pub-2919350397675296, DIRECT, f08c47fec0942fa0",
        200,
        {"Content-Type": "text/plain"}
    )
@app.route('/sw.js')
def serve_sw():
    return app.send_static_file('sw.js')

@app.route('/favicon.ico')
def favicon():
    return app.send_static_file('favicon.ico')

@app.route('/sitemap.xml')
def sitemap():
    """Serve sitemap.xml for SEO"""
    return app.send_static_file('sitemap.xml')

@app.route('/robots.txt')
def robots():
    """Serve robots.txt for SEO"""
    return app.send_static_file('robots.txt')

@app.route('/health')
def health_check():
    """Health check endpoint to monitor application and database status"""
    try:
        db_status = get_db_status()
        return jsonify({
            "status": "healthy",
            "timestamp": get_current_ist_time().isoformat(),
            "database": db_status,
            "version": "1.0.0"
        })
    except Exception as e:
        return jsonify({
            "status": "unhealthy",
            "timestamp": get_current_ist_time().isoformat(),
            "error": str(e),
            "version": "1.0.0"
        }), 500

@app.route('/')
def index():
    """Home page route"""
    try:
        # Get admin-approved featured properties
        featured = list(properties.find({
            "isfeatured": True, 
            "featured_approved": True,
            "status": {"$in": ["live", "approved"]}
        }).limit(6))
        
        # Filter by active owners only
        filtered_featured = []
        for prop in featured:
            owner = owners.find_one({'_id': prop.get('owner_id')}) if prop.get('owner_id') else None
            if owner and owner.get('status') == 'active':
                filtered_featured.append(prop)
        
        # Remove duplicate properties by _id
        seen_ids = set()
        unique_featured = []
        for prop in filtered_featured:
            prop_id = str(prop.get('_id'))
            if prop_id not in seen_ids:
                unique_featured.append(prop)
                seen_ids.add(prop_id)
        unique_featured = convert_object_ids(unique_featured)
        
        # If no featured properties, get recently added properties
        if not unique_featured:
            # First try to get live or approved properties
            recent_properties = list(properties.find({
                "status": {"$in": ["live", "approved"]}
            }).sort("created_at", -1).limit(6))
            
            # If no live properties, get any properties (pending or live)
            if not recent_properties:
                recent_properties = list(properties.find({}).sort("created_at", -1).limit(6))
                

            
            # Filter by active owners only (be more lenient for recently added)
            filtered_recent = []
            for prop in recent_properties:
                owner = owners.find_one({'_id': prop.get('owner_id')}) if prop.get('owner_id') else None
                # Include properties from active owners, or if no owner info available
                if (owner and owner.get('status') == 'active') or not owner:
                    filtered_recent.append(prop)
            
            # Remove duplicates
            seen_ids = set()
            unique_featured = []
            for prop in filtered_recent:
                prop_id = str(prop.get('_id'))
                if prop_id not in seen_ids:
                    unique_featured.append(prop)
                    seen_ids.add(prop_id)
            unique_featured = convert_object_ids(unique_featured)

        # Empty testimonials list - will be populated from database
        testimonials_list = []

        # Get unique cities from properties if possible
        try:
            cities = properties.distinct("city")
        except Exception:
            cities = []

        # Remove duplicate testimonials by id (if exists)
        unique_testimonials = []
        seen_testimonial_ids = set()
        for t in testimonials_list:
            tid = t.get('id') or t.get('_id') or str(t)
            if tid not in seen_testimonial_ids:
                unique_testimonials.append(t)
                seen_testimonial_ids.add(tid)

        # Remove duplicate cities by name (case-insensitive)
        unique_cities = []
        seen_city_names = set()
        for c in cities:
            cname = c.get('name', '').strip().lower() if isinstance(c, dict) else str(c).strip().lower()
            if cname and cname not in seen_city_names:
                unique_cities.append(c)
                seen_city_names.add(cname)

        return render_template('index.html',
                             unique_featured=unique_featured,
                             testimonials=unique_testimonials,
                             cities=unique_cities)
    except Exception as e:

        return render_template('index.html',
                             unique_featured=[],
                             testimonials=[],
                             cities=[])

@app.route('/about')
def about_us():
    """About Us page route"""
    return render_template('about.html')

@app.route('/faq')
def faq():
    """FAQ page for SEO and user support"""
    return render_template('faq.html')

@app.route('/pg-accommodation/<city_slug>')
def location_pg(city_slug):
    """Location-specific PG accommodation page for SEO"""
    # City mapping
    city_mapping = {
        'delhi': {'name': 'Delhi', 'coordinates': {'lat': '28.7041', 'lng': '77.1025'}},
        'mumbai': {'name': 'Mumbai', 'coordinates': {'lat': '19.0760', 'lng': '72.8777'}},
        'bangalore': {'name': 'Bangalore', 'coordinates': {'lat': '12.9716', 'lng': '77.5946'}},
        'bengaluru': {'name': 'Bengaluru', 'coordinates': {'lat': '12.9716', 'lng': '77.5946'}},
        'hyderabad': {'name': 'Hyderabad', 'coordinates': {'lat': '17.3850', 'lng': '78.4867'}},
        'pune': {'name': 'Pune', 'coordinates': {'lat': '18.5204', 'lng': '73.8567'}},
        'chennai': {'name': 'Chennai', 'coordinates': {'lat': '13.0827', 'lng': '80.2707'}},
        'kolkata': {'name': 'Kolkata', 'coordinates': {'lat': '22.5726', 'lng': '88.3639'}},
        'ahmedabad': {'name': 'Ahmedabad', 'coordinates': {'lat': '23.0225', 'lng': '72.5714'}},
        'jaipur': {'name': 'Jaipur', 'coordinates': {'lat': '26.9124', 'lng': '75.7873'}},
        'noida': {'name': 'Noida', 'coordinates': {'lat': '28.5355', 'lng': '77.3910'}}
    }
    
    if city_slug not in city_mapping:
        return redirect('/search')
    
    city_data = city_mapping[city_slug]
    
    # Get property count for this city (you can implement this later)
    try:
        property_count = db.properties.count_documents({'location': {'$regex': city_data['name'], '$options': 'i'}})
    except:
        property_count = None
    
    return render_template('location_pg.html', 
                         city_name=city_data['name'],
                         city_slug=city_slug,
                         city_coordinates=city_data['coordinates'],
                         property_count=property_count)

@app.route('/user/signup')
def user_signup():
    """User signup page route"""
    return render_template('user_signup.html')

@app.route('/search', methods=['GET', 'POST'])
def search_properties():
    """Search properties route"""
    try:
        # Get search parameters from both GET and POST
        if request.method == 'POST':
            keyword = request.form.get('location', '').strip()
            property_type = request.form.get('type', '').strip()
            gender = request.form.get('gender', '').strip()
            price = request.form.get('price', '').strip()
            nearby = request.form.get('nearby', '').strip()
        else:
            keyword = request.args.get('location', '').strip()
            property_type = request.args.get('type', '').strip()
            gender = request.args.get('gender', '').strip()
            price = request.args.get('price', '').strip()
            nearby = request.args.get('nearby', '').strip()

        query = {}
        or_clauses = []
        # Only add filters if any criteria is provided
        if keyword:
            or_clauses.append({'city': {'$regex': keyword, '$options': 'i'}})
            or_clauses.append({'location': {'$regex': keyword, '$options': 'i'}})
            or_clauses.append({'title': {'$regex': keyword, '$options': 'i'}})
        if nearby:
            or_clauses.append({'location': {'$regex': nearby, '$options': 'i'}})
        if or_clauses:
            query['$or'] = or_clauses
        if property_type:
            query['type'] = property_type
        if gender:
            query['gender_preference'] = gender
        if price:
            try:
                price_int = int(price)
                query['price'] = {'$lte': price_int}
            except ValueError:
                pass
        # Always filter by status 'live' or 'approved'
        query['status'] = {'$in': ['live', 'approved']}
        # If no criteria at all, just use status filter
        if not (keyword or property_type or gender or price or nearby):
            query = {'status': {'$in': ['live', 'approved']}}

        search_results = list(properties.find(query).sort("created_at", -1))
        # Filter: only show if owner is active and property is approved/live
        filtered_results = []
        for prop in search_results:
            owner = owners.find_one({'_id': prop.get('owner_id')}) if prop.get('owner_id') else None
            if owner and owner.get('status') == 'active':
                # Clean up room_sharing field if it's a string representation of array
                if 'room_sharing' in prop and isinstance(prop['room_sharing'], str):
                    try:
                        # Try to parse as JSON if it looks like an array string
                        if prop['room_sharing'].startswith('[') and prop['room_sharing'].endswith(']'):
                            import json
                            prop['room_sharing'] = json.loads(prop['room_sharing'])
                    except:
                        # If parsing fails, keep as is
                        pass
                filtered_results.append(prop)
        search_results = convert_object_ids(filtered_results)
        return render_template('search_results.html', properties=search_results)
    except Exception as e:

        return render_template('search_results.html', properties=[])

@app.route('/property/<property_id>')
def property_detail(property_id: str):
    """Property detail page"""
    try:

        
        # Validate ObjectId format
        try:
            ObjectId(property_id)
        except Exception as e:
    
            return "Property not found - Invalid ID format", 404
        
        property_obj = properties.find_one({"_id": ObjectId(property_id)})
        if not property_obj:
    
            return "Property not found", 404
            

        
        # Check if owner is active and property is live/approved
        owner = owners.find_one({"_id": property_obj.get('owner_id')}) if property_obj.get('owner_id') else None
        if not owner:
    
            return "Property not found", 404
            
        if owner.get('status') != 'active':
    
            return "Property not found", 404
            
        if property_obj.get('status', 'pending') not in ['live', 'approved']:
            
            return "Property not found", 404

        # Convert ObjectId to string
        property_obj['_id'] = str(property_obj['_id'])
        
        # Handle owner_id safely
        if 'owner_id' in property_obj:
            property_obj['owner_id'] = str(property_obj['owner_id'])
        else:
            property_obj['owner_id'] = None

        # Fetch owner info
        owner = owners.find_one({"_id": ObjectId(property_obj['owner_id'])}) if property_obj['owner_id'] else None
        property_obj['owner_email'] = owner['email'] if owner else ''
        property_obj['contact_number'] = owner['phone'] if owner else ''
        property_obj['owner_whatsapp'] = owner.get('whatsapp', owner['phone']) if owner else ''

        # Add default values for missing fields
        property_obj.setdefault('average_rating', 0)
        property_obj.setdefault('total_reviews', 0)
        property_obj.setdefault('image_url', '')
        property_obj.setdefault('title', 'Premium PG Accommodation')
        property_obj.setdefault('price', 0)
        property_obj.setdefault('location', 'City Center')
        property_obj.setdefault('city', 'Unknown')
        property_obj.setdefault('type', 'PG')
        property_obj.setdefault('room_sharing', 'Single')
        property_obj.setdefault('gender_preference', 'Any')
        property_obj.setdefault('description', 'This premium PG accommodation offers comfortable living with modern amenities.')

        # Ensure amenities is always present and populated
        if 'amenities' not in property_obj or not property_obj['amenities']:
            # Build amenities from facilities if missing
            amenity_mapping = {
                'meals_included': 'Meals',
                'wifi': 'WiFi',
                'ac': 'AC',
                'parking': 'Parking',
                'laundry': 'Laundry',
                'security': 'Security',
                'gym': 'Gym',
                'cctv': 'CCTV',
                'cleaning': 'Housekeeping',
                'power_backup': 'Power Backup',
                'water_supply': 'Water Supply'
            }
            amenities = []
            for field, label in amenity_mapping.items():
                if property_obj.get(field):
                    amenities.append(label)
            property_obj['amenities'] = amenities

        # Get reviews for this property
        property_reviews = list(reviews.find({"property_id": ObjectId(property_id)}).sort("created_at", -1))
        for review in property_reviews:
            review['_id'] = str(review['_id'])
            review['property_id'] = str(review['property_id'])
            if 'owner_id' in review:
                review['owner_id'] = str(review['owner_id'])
            # Ensure owner_reply and owner_reply_date are always present
            if 'owner_reply' not in review:
                review['owner_reply'] = None
            if 'owner_reply_date' not in review:
                review['owner_reply_date'] = None
        property_obj['reviews'] = property_reviews


        return render_template('property_detail.html', property=property_obj)

    except Exception as e:
        
        import traceback
        traceback.print_exc()
        return "Property not found", 404

# ======================= OWNER AUTHENTICATION ROUTES =======================
@app.route('/api/owners/session-check', methods=['GET'])
def check_session():
    owner_id = session.get('owner_id')
    if not owner_id:
        return jsonify({'status': 'error', 'message': 'No active session'}), 401
    
    owner = owners.find_one({'_id': ObjectId(owner_id)})
    if not owner:
        return jsonify({'status': 'error', 'message': 'Owner not found'}), 404
    
    return jsonify({
        'status': 'success',
        'owner': {
            'id': str(owner['_id']),
            'name': owner.get('name', ''),
            'email': owner['email'],
            'status': owner.get('status', 'pending'),
            'suspension_reason': owner.get('suspension_reason')
        }
    })
    
@app.route('/api/owners/send-signup-otp', methods=['POST'])
def send_signup_otp():
    """Send OTP for owner registration"""
    try:
        data = request.get_json()
        name = data.get('name', '').strip()
        phone = data.get('phone', '').strip()
        email = data.get('email', '').strip().lower()
        password = data.get('password', '')
        
        # Validation
        if not all([name, phone, email, password]):
            return jsonify({'status': 'error', 'message': 'All fields are required'})
        
        if not validate_email(email):
            return jsonify({'status': 'error', 'message': 'Invalid email format'})
        
        if not validate_phone(phone):
            return jsonify({'status': 'error', 'message': 'Invalid phone number format'})
        
        if len(password) < 6:
            return jsonify({'status': 'error', 'message': 'Password must be at least 6 characters long'})
        
        # Check if email or phone already exists
        if owners.find_one({'email': email}):
            return jsonify({'status': 'error', 'message': 'Email already registered'})
        
        if owners.find_one({'phone': phone}):
            return jsonify({'status': 'error', 'message': 'Phone number already registered'})
        
        # Generate OTP
        otp = str(random.randint(100000, 999999))
        
        # Store OTP with user data temporarily
        otp_codes.delete_many({'email': email, 'type': 'signup'})
        otp_codes.insert_one({
            'email': email,
            'otp': otp,
            'type': 'signup',
            'user_data': {
                'name': name,
                'phone': phone,
                'email': email,
                'password': hash_password(password)
            },
            'expires': get_current_ist_time() + timedelta(minutes=10),
            'created_at': get_current_ist_time()
        })
        
        # Send OTP email
        if send_email_otp(email, otp, "account registration"):
            return jsonify({'status': 'success', 'message': 'OTP sent to your email'})
        else:
            return jsonify({'status': 'error', 'message': 'Failed to send OTP. Please try again.'})
        
    except Exception as e:
        return jsonify({'status': 'error', 'message': str(e)})

@app.route('/api/owners/verify-signup-otp', methods=['POST'])
def verify_signup_otp():
    """Verify OTP and create owner account"""
    try:
        data = request.get_json()
        email = data.get('email', '').strip().lower()
        otp = data.get('otp', '').strip()
        
        if not email or not otp:
            return jsonify({'status': 'error', 'message': 'Email and OTP are required'})
        
        # Find OTP record
        otp_record = otp_codes.find_one({
            'email': email, 
            'otp': otp, 
            'type': 'signup',
            'expires': {'$gt': get_current_ist_time()}
        })
        
        if not otp_record:
            return jsonify({'status': 'error', 'message': 'Invalid or expired OTP'})
        
        # Create owner account
        user_data = otp_record['user_data']
        owner_data = {
            'name': user_data['name'],
            'email': user_data['email'],
            'phone': user_data['phone'],
            'password': user_data['password'],
            'is_approved': False,
            'status': 'pending',
            'created_at': get_current_ist_time(),
            'updated_at': get_current_ist_time()
        }
        
        result = owners.insert_one(owner_data)
        
        # Delete OTP record
        otp_codes.delete_one({'_id': otp_record['_id']})
        
        return jsonify({'status': 'success', 'message': 'Account created successfully! Please wait for admin approval.'})
        
    except Exception as e:
        return jsonify({'status': 'error', 'message': str(e)})

@app.route('/api/owners/send-forgot-password-otp', methods=['POST'])
def send_forgot_password_otp():
    """Send OTP for password reset"""
    try:
        data = request.get_json()
        email = data.get('email', '').strip().lower()
        
        if not email or not validate_email(email):
            return jsonify({'status': 'error', 'message': 'Valid email is required'})
        
        # Check if owner exists
        owner = owners.find_one({'email': email})
        if not owner:
            return jsonify({'status': 'error', 'message': 'Email not found in our records'})
        
        # Generate OTP
        otp = str(random.randint(100000, 999999))
        
        # Store OTP
        otp_codes.delete_many({'email': email, 'type': 'forgot_password'})
        otp_codes.insert_one({
            'email': email,
            'otp': otp,
            'type': 'forgot_password',
            'expires': get_current_ist_time() + timedelta(minutes=10),
            'created_at': get_current_ist_time()
        })
        
        # Send OTP email
        if send_email_otp(email, otp, "password reset"):
            return jsonify({'status': 'success', 'message': 'Password reset OTP sent to your email'})
        else:
            return jsonify({'status': 'error', 'message': 'Failed to send OTP. Please try again.'})
        
    except Exception as e:
        return jsonify({'status': 'error', 'message': str(e)})

@app.route('/api/owners/verify-forgot-password-otp', methods=['POST'])
def verify_forgot_password_otp():
    """Verify OTP for password reset"""
    try:
        data = request.get_json()
        email = data.get('email', '').strip().lower()
        otp = data.get('otp', '').strip()
        
        if not email or not otp:
            return jsonify({'status': 'error', 'message': 'Email and OTP are required'})
        
        # Find OTP record
        otp_record = otp_codes.find_one({
            'email': email, 
            'otp': otp, 
            'type': 'forgot_password',
            'expires': {'$gt': get_current_ist_time()}
        })
        
        if not otp_record:
            return jsonify({'status': 'error', 'message': 'Invalid or expired OTP'})
        
        return jsonify({'status': 'success', 'message': 'OTP verified successfully'})
        
    except Exception as e:
        return jsonify({'status': 'error', 'message': str(e)})

@app.route('/api/owners/reset-password', methods=['POST'])
def reset_password():
    """Reset password after OTP verification"""
    try:
        data = request.get_json()
        email = data.get('email', '').strip().lower()
        new_password = data.get('newPassword', '')
        
        if not email or not new_password:
            return jsonify({'status': 'error', 'message': 'Email and password are required'})
        
        if len(new_password) < 6:
            return jsonify({'status': 'error', 'message': 'Password must be at least 6 characters long'})
        
        # Check if there's a valid forgot password OTP (recently verified)
        recent_otp = otp_codes.find_one({
            'email': email,
            'type': 'forgot_password',
            'created_at': {'$gte': get_current_ist_time() - timedelta(minutes=15)}
        })
        
        if not recent_otp:
            return jsonify({'status': 'error', 'message': 'Invalid request. Please verify OTP again.'})
        
        # Update password
        result = owners.update_one(
            {'email': email},
            {
                '$set': {
                    'password': hash_password(new_password),
                    'updated_at': get_current_ist_time()
                }
            }
        )
        
        if result.modified_count > 0:
            # Delete all OTP records for this email
            otp_codes.delete_many({'email': email})
            return jsonify({'status': 'success', 'message': 'Password reset successfully'})
        else:
            return jsonify({'status': 'error', 'message': 'Failed to reset password'})
        
    except Exception as e:
        return jsonify({'status': 'error', 'message': str(e)})

@app.route('/api/owners/login', methods=['POST'])
def owner_login():
    try:
        data = request.get_json()
        
        email = data.get('email', '').strip().lower()
        password = data.get('password', '')
        
        if not email or not password:
            return jsonify({'status': 'error', 'message': 'Email and password are required'}), 400
        
        owner = owners.find_one({'email': email})
        if not owner:
            return jsonify({'status': 'error', 'message': 'Invalid credentials'}), 401
            
        if not verify_password(password, owner['password']):
            return jsonify({'status': 'error', 'message': 'Invalid credentials'}), 401
        
        session['owner_id'] = str(owner['_id'])

        
        return jsonify({
            'status': 'success', 
            'message': 'Login successful',
            'owner': {
                'id': str(owner['_id']),
                'name': owner.get('name', ''),
                'email': owner['email'],
                'is_approved': owner.get('is_approved', False)
            }
        })
        
    except Exception as e:

        return jsonify({'status': 'error', 'message': 'Login failed'}), 500



# ======================= PROPERTY MANAGEMENT ROUTES =======================

@app.route('/api/owners/<owner_id>/properties', methods=['GET'])
def get_owner_properties(owner_id):
    try:
        if not validate_owner_session(owner_id):
            return jsonify({'status': 'error', 'message': 'Unauthorized'})
        owner_properties = list(properties.find({'owner_id': ObjectId(owner_id)}))
        for prop in owner_properties:
            prop['_id'] = str(prop['_id'])
            prop['owner_id'] = str(prop['owner_id'])
        return jsonify({'status': 'success', 'properties': owner_properties})
    except Exception as e:
        return jsonify({'status': 'error', 'message': str(e)})

@app.route('/api/owners/<owner_id>/properties', methods=['POST'])
def add_property(owner_id):
    """Add new property with image upload and deduplication"""
    try:
        if not validate_owner_session(owner_id):
            return jsonify({'status': 'error', 'message': 'Unauthorized or account not approved'})
        subscription = check_subscription_status(owner_id)
        current_properties_count = properties.count_documents({'owner_id': ObjectId(owner_id)})
        if current_properties_count >= subscription['properties_allowed']:
            return jsonify({
                'status': 'error', 
                'message': 'Property limit reached. Please upgrade your subscription.',
                'requires_subscription': True
            })
        data = request.form.to_dict()
        uploaded_images = []
        for i in range(5):
            file = request.files.get(f'image_{i}')
            if file and allowed_file(file.filename):
                upload_result = cloudinary.uploader.upload(file, folder=f'findnearpg/properties/{owner_id}')
                uploaded_images.append(upload_result['secure_url'])
        if len(uploaded_images) < 5:
            return jsonify({'status': 'error', 'message': 'Please upload exactly 5 images'})
        
        # Extract and validate required fields
        title = data.get('title', '').strip()
        property_type = data.get('type', '').strip()
        city = data.get('city', '').strip().lower()
        location = data.get('location', '').strip()
        price = data.get('price', 0)
        room_sharing = data.get('room_sharing', '')
        gender_preference = data.get('gender_preference', '')
        description = data.get('description', '').strip()
        roomSize = data.get('room_size') or None
        num_rooms = data.get('num_rooms')
        
        # Validate required fields
        if not all([title, property_type, city, location, price, room_sharing, gender_preference, description, num_rooms]):
            return jsonify({'status': 'error', 'message': 'All required fields must be filled'})
        
        try:
            price = int(price)
            if price <= 0:
                return jsonify({'status': 'error', 'message': 'Price must be a positive number'})
            num_rooms = int(num_rooms)
            if num_rooms <= 0:
                return jsonify({'status': 'error', 'message': 'Number of rooms must be a positive number'})
        except (ValueError, TypeError):
            return jsonify({'status': 'error', 'message': 'Invalid price or number of rooms format'})
        
        # Process room sharing (can be array from checkboxes or string from dropdown)
        if isinstance(room_sharing, str):
            try:
                room_sharing = json.loads(room_sharing)
            except:
                room_sharing = [room_sharing]
        
        # Process facilities
        facilities = {}
        facility_fields = [
            'meals_included', 'attached_bathroom', 'wifi', 'ac', 'parking', 
            'laundry', 'security', 'gym', 'cctv', 'cleaning', 
            'power_backup', 'water_supply'
        ]
        
        # Check if facilities is sent as JSON array
        facilities_array = data.get('facilities', [])
        if isinstance(facilities_array, str):
            try:
                facilities_array = json.loads(facilities_array)
            except:
                facilities_array = []
        
        # Map frontend facility names to backend field names
        facility_mapping = {
            'meals-included': 'meals_included',
            'attached-bathroom': 'attached_bathroom',
            'wifi': 'wifi',
            'ac': 'ac',
            'parking': 'parking',
            'laundry': 'laundry',
            'security': 'security',
            'gym': 'gym',
            'cctv': 'cctv',
            'cleaning': 'cleaning',
            'power-backup': 'power_backup',
            'water-supply': 'water_supply'
        }
        
        # Initialize all facilities as False
        for field in facility_fields:
            facilities[field] = False
        
        # Set selected facilities to True
        for frontend_facility in facilities_array:
            if frontend_facility in facility_mapping:
                backend_field = facility_mapping[frontend_facility]
                facilities[backend_field] = True
        
        # Process house rules
        house_rules = data.get('house_rules', [])
        if isinstance(house_rules, str):
            try:
                house_rules = json.loads(house_rules)
            except:
                house_rules = [house_rules] if house_rules else []
        
        # Create amenities array from facilities
        amenities = []
        amenity_mapping = {
            'meals_included': 'Meals',
            'wifi': 'WiFi',
            'ac': 'AC',
            'parking': 'Parking',
            'laundry': 'Laundry',
            'security': 'Security',
            'gym': 'Gym',
            'cctv': 'CCTV',
            'cleaning': 'Housekeeping',
            'power_backup': 'Power Backup',
            'water_supply': 'Water Supply'
        }
        
        for facility_key, amenity_name in amenity_mapping.items():
            if facilities.get(facility_key, False):
                amenities.append(amenity_name)
        
        # Create property document
        property_data = {
            'owner_id': ObjectId(owner_id),
            'title': title,
            'type': property_type,
            'city': city,
            'location': location,
            'price': price,
            'room_sharing': room_sharing,
            'gender_preference': gender_preference,
            'room_size': roomSize,
            'num_rooms': num_rooms,
            'floor': data.get('floor', '').strip() or None,
            'description': description,
            'house_rules': house_rules,
            'amenities': amenities,
            'image_urls': uploaded_images,
            'featured': False,  # Default to not featured
            'isfeatured': False,  # Admin approval for featured status
            'featured_approved': False,  # Admin approval status
            'featured_requested': False,  # Owner requested featured status
            'status': 'pending',  # New: property status
            'is_verified': False,  # Admin verification status
            'created_at': get_current_ist_time(),
            'updated_at': get_current_ist_time()
        }
        
        # Add facilities
        property_data.update(facilities)
        
        # Add default values
        property_data = add_default_property_values(property_data)
        
        # Insert property
        result = properties.insert_one(property_data)
        
        return jsonify({
            'status': 'success', 
            'message': 'Property added successfully! Redirecting to manage properties...',
            'property_id': str(result.inserted_id),
            'redirect_to': 'manage-properties'
        })
        
    except Exception as e:

        import traceback
        traceback.print_exc()
        return jsonify({'status': 'error', 'message': f'Server error: {str(e)}'})

@app.route('/api/owners/<owner_id>/properties/<property_id>', methods=['PUT'])
def update_property(owner_id, property_id):
    """Update property with image deduplication and replacement"""
    try:
        if not validate_owner_session(owner_id):
            return jsonify({'status': 'error', 'message': 'Unauthorized'})
        existing_property = properties.find_one({'_id': ObjectId(property_id), 'owner_id': ObjectId(owner_id)})
        if not existing_property:
            return jsonify({'status': 'error', 'message': 'Property not found'})
        data = request.form.to_dict()
        files = request.files
        existing_urls = request.form.getlist('existing_image_urls')  # array of URLs from client
        new_image_urls = []
        images_to_delete = []  # Track images that will be replaced
        
        # First, ensure we have existing URLs to work with
        if not existing_urls or len(existing_urls) < 5:
            # If no existing URLs provided, get them from the database
            existing_property_urls = existing_property.get('image_urls', [])
            existing_urls = existing_property_urls + [''] * (5 - len(existing_property_urls))
        
        for i in range(5):
            file = files.get(f'image_{i}')
            if file and allowed_file(file.filename):
                # New image uploaded - mark old image for deletion
                if i < len(existing_urls) and existing_urls[i]:
                    images_to_delete.append(existing_urls[i])
                
                # Upload new image
                upload_result = cloudinary.uploader.upload(file, folder=f'findnearpg/properties/{property_id}')
                new_image_urls.append(upload_result['secure_url'])
            elif i < len(existing_urls) and existing_urls[i]:
                # Keep existing image
                new_image_urls.append(existing_urls[i])
            else:
                # No new image and no existing image for this slot
                new_image_urls.append('')
        
        # Remove empty URLs and ensure we have exactly 5 images
        new_image_urls = [url for url in new_image_urls if url]
        if len(new_image_urls) != 5:
            return jsonify({'status': 'error', 'message': 'Exactly 5 images required after update'})
        
        # Delete replaced images from Cloudinary
        if images_to_delete:
            delete_images_from_cloudinary(images_to_delete)
        
        # Update property document
        properties.update_one({'_id': ObjectId(property_id)}, {'$set': {'image_urls': new_image_urls}})
        
        # Extract and validate required fields (same as add_property)
        title = data.get('title', '').strip()
        property_type = data.get('type', '').strip()
        city = data.get('city', '').strip().lower()
        location = data.get('location', '').strip()
        price = data.get('price', 0)
        room_sharing = data.get('room_sharing', '')
        gender_preference = data.get('gender_preference', '')
        description = data.get('description', '').strip()
        
        # Validate required fields
        if not all([title, property_type, city, location, price, room_sharing, gender_preference, description]):
            return jsonify({'status': 'error', 'message': 'All required fields must be filled'})
        
        try:
            price = int(price)
        except (ValueError, TypeError):
            return jsonify({'status': 'error', 'message': 'Invalid price format'})
        
        # Process room sharing
        if isinstance(room_sharing, str):
            try:
                room_sharing = json.loads(room_sharing)
            except:
                room_sharing = [room_sharing]
        
        # Process facilities
        facilities = {}
        facility_fields = [
            'meals_included', 'attached_bathroom', 'wifi', 'ac', 'parking', 
            'laundry', 'security', 'gym', 'cctv', 'cleaning', 
            'power_backup', 'water_supply'
        ]
        
        # Check if facilities is sent as JSON array
        facilities_array = data.get('facilities', [])
        if isinstance(facilities_array, str):
            try:
                facilities_array = json.loads(facilities_array)
            except:
                facilities_array = []
        
        # Map frontend facility names to backend field names
        facility_mapping = {
            'meals-included': 'meals_included',
            'attached-bathroom': 'attached_bathroom',
            'wifi': 'wifi',
            'ac': 'ac',
            'parking': 'parking',
            'laundry': 'laundry',
            'security': 'security',
            'gym': 'gym',
            'cctv': 'cctv',
            'cleaning': 'cleaning',
            'power-backup': 'power_backup',
            'water-supply': 'water_supply'
        }
        
        # Initialize all facilities as False
        for field in facility_fields:
            facilities[field] = False
        
        # First, check if facilities are sent as individual boolean fields (for updates)
        for field in facility_fields:
            value = data.get(field, False)
            if value in [True, 'true', 'on', '1']:
                facilities[field] = True
        
        # Then, also check if facilities are sent as JSON array (for new additions)
        for frontend_facility in facilities_array:
            if frontend_facility in facility_mapping:
                backend_field = facility_mapping[frontend_facility]
                facilities[backend_field] = True
        
        # Process house rules
        house_rules = data.get('house_rules', [])
        if isinstance(house_rules, str):
            try:
                house_rules = json.loads(house_rules)
            except:
                house_rules = [house_rules] if house_rules else []
        
        # Create amenities array
        amenities = []
        amenity_mapping = {
            'meals_included': 'Meals',
            'wifi': 'WiFi',
            'ac': 'AC',
            'parking': 'Parking',
            'laundry': 'Laundry',
            'security': 'Security',
            'gym': 'Gym',
            'cctv': 'CCTV',
            'cleaning': 'Housekeeping',
            'power_backup': 'Power Backup',
            'water_supply': 'Water Supply'
        }
        
        for facility_key, amenity_name in amenity_mapping.items():
            if facilities.get(facility_key, False):
                amenities.append(amenity_name)
        
        # Update data
        update_data = {
            'title': title,
            'type': property_type,
            'city': city,
            'location': location,
            'price': price,
            'room_sharing': room_sharing,
            'gender_preference': gender_preference,
            'room_size': data.get('room_size') or None,
            'floor': data.get('floor', '').strip() or None,
            'description': description,
            'house_rules': house_rules,
            'amenities': amenities,
            'updated_at': get_current_ist_time()
        }
        
        # Add facilities
        update_data.update(facilities)
        
        # Update property
        result = properties.update_one(
            {'_id': ObjectId(property_id)},
            {'$set': update_data}
        )
        
        if result.modified_count > 0:
            return jsonify({'status': 'success', 'message': 'Property updated successfully'})
        else:
            return jsonify({'status': 'error', 'message': 'No changes made'})
        
    except Exception as e:
        return jsonify({'status': 'error', 'message': str(e)})

def extract_public_id(url):
    from urllib.parse import urlparse
    path = urlparse(url).path
    
    # Split the path and remove the first 3 parts (cloud_name, resource_type, delivery_type)
    parts = path.split('/')
    
            # Remove the first 3 parts: ['', 'dwdicluzt', 'image', 'upload', 'v1753554774', 'findnearpg', 'properties', ...]
    if len(parts) >= 4:
        # Skip: '', 'dwdicluzt', 'image', 'upload', 'v1753554774'
        # Start from index 5 to get: 'findnearpg', 'properties', ...
        public_id_parts = parts[5:]
        # Remove file extension from the last part
        if public_id_parts and '.' in public_id_parts[-1]:
            public_id_parts[-1] = public_id_parts[-1].rsplit('.', 1)[0]
        
        public_id = '/'.join(public_id_parts)
        return public_id
    else:
        return None

def delete_images_from_cloudinary(image_urls):
    """Delete multiple images from Cloudinary"""
    if not image_urls:
        return
    
    for url in image_urls:
        if url and 'cloudinary.com' in url:
            try:
                public_id = extract_public_id(url)
                if public_id:
                    cloudinary.uploader.destroy(public_id)
            
            except Exception as e:
                pass
        else:
            pass


def delete_property_folder_from_cloudinary(property_id):
    """Delete all images from a specific property folder in Cloudinary"""
    try:
        # List all resources in the property folder
        folder_path = f'findnearpg/properties/{property_id}'
        result = cloudinary.api.resources(type='upload', prefix=folder_path, max_results=100)
        
        if result.get('resources'):
            for resource in result['resources']:
                try:
                    cloudinary.uploader.destroy(resource['public_id'])

                except Exception as e:
                    pass
        else:
            pass
            
    except Exception as e:
        pass


@app.route('/api/owners/<owner_id>/properties/<property_id>', methods=['GET'])
def get_property(owner_id, property_id):
    """Get single property details for editing"""
    try:
        if not validate_owner_session(owner_id):
            return jsonify({'status': 'error', 'message': 'Unauthorized'})
        
        property_data = properties.find_one({
            '_id': ObjectId(property_id),
            'owner_id': ObjectId(owner_id)
        })
        
        if not property_data:
            return jsonify({'status': 'error', 'message': 'Property not found'})
        
        # Convert ObjectIds to strings
        property_data['_id'] = str(property_data['_id'])
        property_data['owner_id'] = str(property_data['owner_id'])
        
        return jsonify({'status': 'success', 'property': property_data})
        
    except Exception as e:
        return jsonify({'status': 'error', 'message': str(e)})

@app.route('/api/owners/<owner_id>/properties/<property_id>', methods=['DELETE'])
def delete_property(owner_id, property_id):
    try:
        if not validate_owner_session(owner_id):
            return jsonify({'status': 'error', 'message': 'Unauthorized'})
        
        # Get property data first to extract image URLs
        property_data = properties.find_one({
            '_id': ObjectId(property_id),
            'owner_id': ObjectId(owner_id)
        })
        
        if not property_data:
            return jsonify({'status': 'error', 'message': 'Property not found'})
        
        # Delete images from Cloudinary first
        image_urls = property_data.get('image_urls', [])
        if image_urls:
            delete_images_from_cloudinary(image_urls)
        
        # Also delete any orphaned images in the property folder
        delete_property_folder_from_cloudinary(property_id)
        
        # Delete property from database
        result = properties.delete_one({
            '_id': ObjectId(property_id),
            'owner_id': ObjectId(owner_id)
        })
        
        if result.deleted_count > 0:
            # Also delete related notifications, reviews, enquiries, and ratings
            notifications.delete_many({'property_id': ObjectId(property_id)})
            reviews.delete_many({'property_id': ObjectId(property_id)})
            enquiries.delete_many({'property_id': ObjectId(property_id)})
            try:
                ratings.delete_many({'property_id': ObjectId(property_id)})
            except Exception:
                pass  # If ratings collection does not exist, skip
            return jsonify({'status': 'success', 'message': 'Property deleted successfully'})
        else:
            return jsonify({'status': 'error', 'message': 'Property not found'})
    except Exception as e:
        return jsonify({'status': 'error', 'message': str(e)})

# ======================= DASHBOARD AND STATISTICS ROUTES =======================

@app.route('/api/owners/<owner_id>/dashboard', methods=['GET'])
def get_dashboard_data(owner_id):
    """Get dashboard overview data"""
    try:
        if not validate_owner_session(owner_id):
            return jsonify({'status': 'error', 'message': 'Unauthorized'})
        
        # Get owner information
        owner = owners.find_one({'_id': ObjectId(owner_id)})
        if not owner:
            return jsonify({'status': 'error', 'message': 'Owner not found'})
        
        # Get owner's properties with better error handling
        owner_properties = list(properties.find({'owner_id': ObjectId(owner_id)}))
        
        # If no properties exist for this owner, return empty list
        if not owner_properties:
            owner_properties = []
        
        # Ensure all properties have required fields and convert ObjectIds
        for prop in owner_properties:
            prop.setdefault('status', 'pending')
            prop.setdefault('num_rooms', 1)
            prop.setdefault('price', 0)
            prop.setdefault('image_urls', [])
            
        # Convert all ObjectIds to strings
        owner_properties = convert_object_ids(owner_properties)
            
        # Calculate statistics
        total_properties = len(owner_properties)
        total_rooms = sum(int(prop.get('num_rooms', 1)) for prop in owner_properties)
        total_revenue = sum(int(prop.get('price', 0)) * int(prop.get('num_rooms', 1)) for prop in owner_properties)
        avg_revenue = total_revenue // max(total_properties, 1) if total_properties > 0 else 0
        
        # Get recent notifications
        recent_notifications = list(notifications.find(
            {'owner_id': ObjectId(owner_id)},
            sort=[('created_at', -1)],
            limit=5
        ))
        
        # Convert notifications ObjectIds to strings
        recent_notifications = convert_object_ids(recent_notifications)
        
        stats = {
            'total_properties': total_properties,
            'total_rooms': total_rooms,
            'avg_revenue': int(avg_revenue)
        }
        
        # Owner status information
        owner_status = {
            'status': owner.get('status', 'pending'),
            'suspension_reason': owner.get('suspension_reason'),
            'appeal_status': owner.get('appeal_status'),
            'appeal_message': owner.get('appeal_message'),
            'admin_response': owner.get('admin_response')
        }
        
        response_data = {
            'status': 'success',
            'data': {
                'properties': owner_properties,
                'stats': stats,
                'notifications': recent_notifications,
                'owner_status': owner_status
            }
        }
        
        return jsonify(response_data)
        
    except Exception as e:
        return jsonify({'status': 'error', 'message': str(e)})


# ======================= NOTIFICATION MANAGEMENT ROUTES =======================

@app.route('/api/owners/<owner_id>/notifications', methods=['GET'])
def get_notifications(owner_id):
    """Get owner notifications"""
    try:
        if not validate_owner_session(owner_id):
            return jsonify({'status': 'error', 'message': 'Unauthorized'})
        
        # Get all notifications for owner
        owner_notifications = list(notifications.find(
            {'owner_id': ObjectId(owner_id)},
            sort=[('created_at', -1)]
        ))
        owner_notifications = convert_object_ids(owner_notifications)
        

        
        return jsonify({
            'status': 'success',
            'notifications': owner_notifications
        })
        
    except Exception as e:
        return jsonify({'status': 'error', 'message': str(e)})

@app.route('/api/owners/<owner_id>/notifications/<notification_id>/details', methods=['GET'])
def get_notification_details(owner_id, notification_id):
    """Get detailed notification information with subscription check"""
    try:
        if not validate_owner_session(owner_id):
            return jsonify({'status': 'error', 'message': 'Unauthorized'})
        
        # Find notification
        notification = notifications.find_one({
            '_id': ObjectId(notification_id),
            'owner_id': ObjectId(owner_id)
        })
        
        if not notification:
            return jsonify({'status': 'error', 'message': 'Notification not found'})
        
        # Check subscription for viewing contact details
        subscription = check_subscription_status(owner_id)
        
        if not subscription['active']:
            # For free users, check if they've already viewed one notification
            viewed_notifications = notifications.count_documents({
                'owner_id': ObjectId(owner_id),
                'read': True
            })
            
            if viewed_notifications >= 1:
                return jsonify({
                    'status': 'error',
                    'message': 'Subscription required to view more notifications',
                    'requires_subscription': True
                })
        
        # Get associated enquiry details
        enquiry_id = notification.get('enquiry_id')
        if enquiry_id:
            enquiry = enquiries.find_one({'_id': ObjectId(enquiry_id)})
            if enquiry:
                # Filter contact info based on subscription
                enquiry = filter_contact_info_by_subscription(owner_id, enquiry)
                
                # Mark notification as read
                notifications.update_one(
                    {'_id': ObjectId(notification_id)},
                    {'$set': {'read': True, 'read_at': get_current_ist_time()}}
                )
                
                return jsonify({
                    'status': 'success',
                    'enquiry': {
                        'user_name': enquiry.get('user_name', 'Anonymous'),
                        'user_email': enquiry.get('user_email', ''),
                        'user_phone': enquiry.get('user_phone', ''),
                        'message': enquiry.get('message', ''),
                        'created_at': enquiry.get('created_at')
                    }
                })
        
        return jsonify({'status': 'error', 'message': 'Enquiry details not found'})
        
    except Exception as e:
        return jsonify({'status': 'error', 'message': str(e)})

@app.route('/api/owners/<owner_id>/messages', methods=['GET'])
def get_owner_messages(owner_id):
    """Get owner messages/enquiries"""
    try:
        if not validate_owner_session(owner_id):
            return jsonify({'status': 'error', 'message': 'Unauthorized'})
        
        # Get enquiries for this owner's properties
        owner_enquiries = list(enquiries.find(
            {'owner_id': ObjectId(owner_id)},
            sort=[('created_at', -1)]
        ))
        
        messages = []
        for enquiry in owner_enquiries:
            # Get property title
            property_data = properties.find_one({'_id': enquiry['property_id']})
            property_title = property_data.get('title', 'Property') if property_data else 'Property'
            
            message = {
                '_id': str(enquiry['_id']),
                'user_name': enquiry.get('user_name', 'Anonymous'),
                'user_email': enquiry.get('user_email', ''),
                'user_phone': enquiry.get('user_phone', ''),
                'message': enquiry.get('message', ''),
                'property_title': property_title,
                'created_at': enquiry.get('created_at'),
                'read': False  # You can add a read field to enquiries collection
            }
            messages.append(message)
        
        return jsonify({
            'status': 'success',
            'messages': messages,
            'has_subscription': check_subscription_status(owner_id)['active']
        })
        
    except Exception as e:
        return jsonify({'status': 'error', 'message': str(e)})

@app.route('/api/owners/<owner_id>/notifications/count', methods=['GET'])
def get_notification_count(owner_id):
    """Get unread notification count"""
    try:
        if not validate_owner_session(owner_id):
            return jsonify({'status': 'error', 'message': 'Unauthorized'})
        
        unread_count = notifications.count_documents({
            'owner_id': ObjectId(owner_id),
            'read': {'$ne': True}
        })
        
        return jsonify({
            'status': 'success',
            'count': unread_count
        })
        
    except Exception as e:
        return jsonify({'status': 'error', 'message': str(e)})

@app.route('/api/owners/<owner_id>/messages/<message_id>', methods=['GET'])
def get_message_details(owner_id, message_id):
    """Get detailed message information"""
    try:
        if not validate_owner_session(owner_id):
            return jsonify({'status': 'error', 'message': 'Unauthorized'})
        
        enquiry = enquiries.find_one({
            '_id': ObjectId(message_id),
            'owner_id': ObjectId(owner_id)
        })
        
        if not enquiry:
            return jsonify({'status': 'error', 'message': 'Message not found'})
        
        # Get property title
        property_data = properties.find_one({'_id': enquiry['property_id']})
        property_title = property_data.get('title', 'Property') if property_data else 'Property'
        
        message = {
            '_id': str(enquiry['_id']),
            'user_name': enquiry.get('user_name', 'Anonymous'),
            'user_email': enquiry.get('user_email', ''),
            'user_phone': enquiry.get('user_phone', ''),
            'message': enquiry.get('message', ''),
            'property_title': property_title,
            'created_at': enquiry.get('created_at')
        }
        
        return jsonify({
            'status': 'success',
            'message': message,
            'has_subscription': check_subscription_status(owner_id)['active']
        })
        
    except Exception as e:
        return jsonify({'status': 'error', 'message': str(e)})


# ======================= REVIEW MANAGEMENT ROUTES =======================
@app.route('/api/owners/<owner_id>/reviews', methods=['GET'])
def get_owner_reviews(owner_id):
    """Get all reviews for owner's properties with enhanced filtering"""
    try:
        if not validate_owner_session(owner_id):
            return jsonify({'status': 'error', 'message': 'Unauthorized'})
        
        # Get all property IDs for this owner (all statuses)
        owner_property_objs = list(properties.find({'owner_id': ObjectId(owner_id)}, {'_id': 1, 'title': 1}))
        owner_property_ids = [p['_id'] for p in owner_property_objs]
        property_id_to_title = {str(p['_id']): p.get('title', 'Property') for p in owner_property_objs}
        
        if not owner_property_ids:
            return jsonify({'status': 'success', 'reviews': []})
        
        # Get reviews for these properties with enhanced data
        property_reviews = list(reviews.find(
            {'property_id': {'$in': owner_property_ids}},
            sort=[('created_at', -1)]
        ))
        
        # Filter contact information based on subscription
        subscription = check_subscription_status(owner_id)
        
        for review in property_reviews:
            if not subscription['active']:
                # Hide phone numbers and emails in review comments for free users
                comment = review.get('comment', '')
                phone_pattern = r'\b[6-9]\d{9}\b'
                email_pattern = r'\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b'
                comment = re.sub(phone_pattern, '*' * 10, comment)
                comment = re.sub(email_pattern, lambda m: '*' * len(m.group(0)), comment)
                review['comment'] = comment
            
            # Convert ObjectIds
            review['_id'] = str(review['_id'])
            review['property_id'] = str(review['property_id'])
            if 'user_id' in review:
                review['user_id'] = str(review['user_id'])
            if 'owner_id' in review:
                review['owner_id'] = str(review['owner_id'])
            
            # Add property title and enhanced data
            review['property_title'] = property_id_to_title.get(review['property_id'], 'Property')
            review['user_name'] = review.get('user_name', 'Anonymous User')
            review['rating'] = review.get('rating', 0)
            review['title'] = review.get('title', 'Review')
            review['comment'] = review.get('comment', 'No comment provided')
            review['created_at'] = review.get('created_at')
            review['owner_reply'] = review.get('owner_reply', None)
            review['owner_reply_date'] = review.get('owner_reply_date', None)
        
        return jsonify({
            'status': 'success',
            'reviews': property_reviews
        })
        
    except Exception as e:

        return jsonify({'status': 'error', 'message': str(e)})
@app.route('/api/owners/<owner_id>/reviews/<review_id>/reply', methods=['POST'])
def reply_to_review(owner_id, review_id):
    """Enhanced reply to review with validation"""
    try:

        if not validate_owner_session(owner_id):

            return jsonify({'status': 'error', 'message': 'Unauthorized'})
        data = request.get_json()
        reply = data.get('reply', '').strip()

        # Validation
        if not reply:

            return jsonify({'status': 'error', 'message': 'Reply cannot be empty'})
        if len(reply) < 10:

            return jsonify({'status': 'error', 'message': 'Reply must be at least 10 characters long'})
        if len(reply) > 500:

            return jsonify({'status': 'error', 'message': 'Reply cannot exceed 500 characters'})
        # Check if review exists and belongs to owner's property
        review = reviews.find_one({'_id': ObjectId(review_id)})

        if not review:

            return jsonify({'status': 'error', 'message': 'Review not found'})
        property_data = properties.find_one({'_id': review['property_id']})

        if not property_data or str(property_data['owner_id']) != owner_id:

            return jsonify({'status': 'error', 'message': 'Unauthorized to reply to this review'})
        # Check if reply already exists
        if review.get('owner_reply'):

            return jsonify({'status': 'error', 'message': 'You have already replied to this review'})
        # Update review with owner reply
        result = reviews.update_one(
            {'_id': ObjectId(review_id)},
            {
                '$set': {
                    'owner_reply': reply,
                    'owner_reply_date': get_current_ist_time(),
                    'updated_at': get_current_ist_time()
                }
            }
        )

        if result.modified_count > 0:
            # Create notification for the user who wrote the review
            if review.get('user_id'):
                notification_data = {
                    'user_id': review['user_id'],
                    'property_id': review['property_id'],
                    'owner_id': ObjectId(owner_id),
                    'type': 'owner_reply',
                    'message': f"Property owner replied to your review",
                    'read': False,
                    'created_at': get_current_ist_time()
                }
                notifications.insert_one(notification_data)
            return jsonify({'status': 'success', 'message': 'Reply posted successfully'})
        else:

            return jsonify({'status': 'error', 'message': 'Failed to post reply'}), 400
    except Exception as e:

        return jsonify({'status': 'error', 'message': str(e)})
# ======================= SUBSCRIPTION MANAGEMENT ROUTES =======================

@app.route('/api/owners/<owner_id>/subscription/status', methods=['GET'])
def get_subscription_status(owner_id):
    """Get current subscription status with enhanced details"""
    try:
        if not validate_owner_session(owner_id):
            return jsonify({'status': 'error', 'message': 'Unauthorized'})
        
        subscription = check_subscription_status(owner_id)
        
        # Enhanced plan details with professional information
        plan_details = {
            'free': {
                'name': 'Free Plan',
                'display_name': 'Basic Plan',
                'features': ['1 Property', 'Basic Dashboard', 'Email Support'],
                'upgrade_message': 'Upgrade to add more properties and access premium features',
                'savings': '₹0',
                'popular': False,
                'best_value': False
            },
            '1month': {
                'name': '1 Month Plan',
                'display_name': 'Basic Plan',
                'features': ['Up to 10 Properties', 'View Contact Details', 'Priority Support', 'Basic Analytics'],
                'upgrade_message': None,
                'savings': '₹0',
                'popular': False,
                'best_value': False
            },
            '3month': {
                'name': '3 Month Plan',
                'display_name': 'Professional Plan',
                'features': ['Up to 25 Properties', 'View Contact Details', 'Priority Support', 'Featured Properties', 'Advanced Analytics'],
                'upgrade_message': None,
                'savings': '₹398',
                'popular': True,
                'best_value': False
            },
            '12month': {
                'name': '12 Month Plan',
                'display_name': 'Enterprise Plan',
                'features': ['Unlimited Properties', 'View Contact Details', '24/7 Priority Support', 'Featured Properties', 'Advanced Analytics', 'Custom Branding'],
                'upgrade_message': None,
                'savings': '₹1089',
                'popular': False,
                'best_value': True
            }
        }
        
        # Add plan details to subscription
        subscription['plan_details'] = plan_details.get(subscription['plan'], plan_details['free'])
        
        # Calculate days remaining
        if subscription.get('endDate'):
            # Ensure both dates are timezone-aware for comparison
            end_date = subscription['endDate']
            if end_date.tzinfo is None:
                end_date = end_date.replace(tzinfo=timezone.utc)
            
            current_time = get_current_ist_time()
            days_remaining = max(0, (end_date - current_time).days)
            subscription['days_remaining'] = days_remaining
            subscription['is_expired'] = days_remaining <= 0
        else:
            subscription['days_remaining'] = 0
            subscription['is_expired'] = True
        
        # Determine if can upgrade/renew
        subscription['can_upgrade'] = not subscription['active'] or subscription['is_expired']
        subscription['can_renew'] = subscription['active'] and not subscription['is_expired']
        
        return jsonify({
            'status': 'success',
            'subscription': subscription
        })
        
    except Exception as e:
        return jsonify({'status': 'error', 'message': str(e)})

# Add these to your existing Flask routes

@app.route('/api/owners/<owner_id>/subscription/plans', methods=['GET'])
def get_subscription_plans(owner_id):
    """Get enhanced subscription plans with professional details"""
    try:
        if not validate_owner_session(owner_id):
            return jsonify({'status': 'error', 'message': 'Unauthorized'})
        
        plans = [
            {
                'id': '1month',
                'name': 'Basic Plan',
                'display_name': 'Basic Plan',
                'duration': '1 Month',
                'price': 299,
                'savings': '₹0',
                'features': [
                    'Up to 10 Properties',
                    'View Contact Details', 
                    'Priority Support',
                    'Basic Analytics'
                ],
                'duration_days': 30,
                'qr_code': '/static/qr-299.jpg',
                'popular': False,
                'best_value': False,
                'button_text': 'Get Started',
                'button_icon': 'fas fa-rocket',
                'button_class': 'btn-primary'
            },
            {
                'id': '3month',
                'name': 'Professional Plan',
                'display_name': 'Professional Plan',
                'duration': '3 Months',
                'price': 499,
                'savings': '₹398',
                'features': [
                    'Up to 25 Properties',
                    'View Contact Details',
                    'Priority Support',
                    'Featured Properties',
                    'Advanced Analytics'
                ],
                'duration_days': 90,
                'qr_code': '/static/qr-499.jpg',
                'popular': True,
                'best_value': False,
                'button_text': 'Choose Popular',
                'button_icon': 'fas fa-crown',
                'button_class': 'btn-warning'
            },
            {
                'id': '12month',
                'name': 'Enterprise Plan',
                'display_name': 'Enterprise Plan',
                'duration': '12 Months',
                'price': 2499,
                'savings': '₹1089',
                'features': [
                    'Unlimited Properties',
                    'View Contact Details',
                    '24/7 Priority Support',
                    'Featured Properties',
                    'Advanced Analytics',
                    'Custom Branding'
                ],
                'duration_days': 365,
                'qr_code': '/static/qr-2499.jpg',
                'popular': False,
                'best_value': True,
                'button_text': 'Go Premium',
                'button_icon': 'fas fa-gem',
                'button_class': 'btn-success'
            }
        ]
        
        return jsonify({'status': 'success', 'plans': plans})
        
    except Exception as e:
        return jsonify({'status': 'error', 'message': str(e)})

@app.route('/api/owners/<owner_id>/payments', methods=['GET'])
def get_payment_history(owner_id):
    """Get enhanced payment history for owner"""
    try:
        if not validate_owner_session(owner_id):
            return jsonify({'status': 'error', 'message': 'Unauthorized'})
        
        # Get payment history from subscriptions collection
        payment_history = list(subscriptions.find(
            {'owner_id': ObjectId(owner_id)},
            sort=[('created_at', -1)]
        ))
        
        # Convert ObjectId and dates
        for payment in payment_history:
            payment['_id'] = str(payment['_id'])
            payment['owner_id'] = str(payment['owner_id'])
            
            # Format dates with timezone handling
            if 'created_at' in payment and payment['created_at']:
                if payment['created_at'].tzinfo is None:
                    payment['created_at'] = payment['created_at'].replace(tzinfo=timezone.utc)
                payment['created_at'] = payment['created_at'].isoformat()
            
            if 'startDate' in payment and payment['startDate']:
                if payment['startDate'].tzinfo is None:
                    payment['startDate'] = payment['startDate'].replace(tzinfo=timezone.utc)
                payment['startDate'] = payment['startDate'].isoformat()
            
            if 'endDate' in payment and payment['endDate']:
                if payment['endDate'].tzinfo is None:
                    payment['endDate'] = payment['endDate'].replace(tzinfo=timezone.utc)
                payment['endDate'] = payment['endDate'].isoformat()
            
            # Add plan display name
            plan_names = {
                '1month': 'Basic Plan',
                '3month': 'Professional Plan', 
                '12month': 'Enterprise Plan'
            }
            payment['plan_display_name'] = plan_names.get(payment.get('plan', ''), payment.get('plan', ''))
            
            # Add status badge class
            status_classes = {
                'pending': 'status-pending',
                'approved': 'status-active',
                'rejected': 'status-rejected',
                'expired': 'status-expired'
            }
            payment['status_class'] = status_classes.get(payment.get('status', ''), 'status-pending')
        
        return jsonify({
            'status': 'success',
            'payments': payment_history
        })
        
    except Exception as e:
        return jsonify({'status': 'error', 'message': str(e)})

@app.route('/api/owners/<owner_id>/payments/<payment_id>/verify', methods=['POST'])
def verify_payment(owner_id, payment_id):
    """Verify payment with UTR number"""
    try:
        if not validate_owner_session(owner_id):
            return jsonify({'status': 'error', 'message': 'Unauthorized'})
        
        data = request.get_json()
        utr_number = data.get('utr_number', '').strip()
        
        if not utr_number:
            return jsonify({'status': 'error', 'message': 'UTR number is required'})
        
        # Validate UTR number format
        if not utr_number.isdigit():
            return jsonify({'status': 'error', 'message': 'UTR number must contain only numbers'})
        
        if len(utr_number) != 12:
            return jsonify({'status': 'error', 'message': 'UTR number must be exactly 12 digits long'})
        
        # Update payment record with UTR number and set status to pending
        result = subscriptions.update_one(
            {
                '_id': ObjectId(payment_id),
                'owner_id': ObjectId(owner_id)
            },
            {
                '$set': {
                    'utr_number': utr_number,
                    'status': 'pending',
                    'updated_at': get_current_ist_time()
                }
            }
        )
        
        if result.modified_count > 0:
            return jsonify({
                'status': 'success', 
                'message': 'Payment verification submitted! Please wait for admin confirmation.'
            })
        else:
            return jsonify({'status': 'error', 'message': 'Payment record not found'})
        
    except Exception as e:
        return jsonify({'status': 'error', 'message': str(e)})

@app.route('/api/owners/<owner_id>/notifications/<notification_id>/read', methods=['PUT'])
def mark_notification_as_read(owner_id, notification_id):
    """Mark notification as read"""
    try:
        if not validate_owner_session(owner_id):
            return jsonify({'status': 'error', 'message': 'Unauthorized'})
        
        result = notifications.update_one(
            {
                '_id': ObjectId(notification_id),
                'owner_id': ObjectId(owner_id)
            },
            {
                '$set': {
                    'read': True,
                    'read_at': get_current_ist_time()
                }
            }
        )
        
        if result.modified_count > 0:
            return jsonify({'status': 'success', 'message': 'Notification marked as read'})
        else:
            return jsonify({'status': 'error', 'message': 'Notification not found'})
        
    except Exception as e:
        return jsonify({'status': 'error', 'message': str(e)})

@app.route('/api/owners/<owner_id>/notifications/read-all', methods=['PUT'])
def mark_all_notifications_as_read(owner_id):
    """Mark all notifications as read"""
    try:
        if not validate_owner_session(owner_id):
            return jsonify({'status': 'error', 'message': 'Unauthorized'})
        
        result = notifications.update_many(
            {
                'owner_id': ObjectId(owner_id),
                'read': {'$ne': True}
            },
            {
                '$set': {
                    'read': True,
                    'read_at': get_current_ist_time()
                }
            }
        )
        
        return jsonify({
            'status': 'success', 
            'message': f'{result.modified_count} notifications marked as read'
        })
        
    except Exception as e:
        return jsonify({'status': 'error', 'message': str(e)})

@app.route('/api/owners/<owner_id>/properties/status-counts', methods=['GET'])
def get_property_status_counts(owner_id):
    """Get counts of properties by status"""
    try:
        if not validate_owner_session(owner_id):
            return jsonify({'status': 'error', 'message': 'Unauthorized'})
        
        pipeline = [
            {
                '$match': {
                    'owner_id': ObjectId(owner_id)
                }
            },
            {
                '$group': {
                    '_id': '$status',
                    'count': {'$sum': 1}
                }
            }
        ]
        
        status_counts = list(properties.aggregate(pipeline))
        
        # Convert to dictionary format
        counts = {
            'live': 0,
            'stopped': 0,
            'pending': 0,
            'approved': 0
        }
        
        for item in status_counts:
            status = item['_id']
            if status in counts:
                counts[status] = item['count']
        
        return jsonify({'status': 'success', 'counts': counts})
        
    except Exception as e:
        return jsonify({'status': 'error', 'message': str(e)})

@app.route('/api/owners/<owner_id>/analytics', methods=['GET'])
def get_owner_analytics(owner_id):
    """Get analytics data for owner dashboard"""
    try:
        if not validate_owner_session(owner_id):
            return jsonify({'status': 'error', 'message': 'Unauthorized'})
        
        # Property statistics
        total_properties = properties.count_documents({'owner_id': ObjectId(owner_id)})
        live_properties = properties.count_documents({
            'owner_id': ObjectId(owner_id),
            'status': 'live'
        })
        
        # Enquiry statistics
        total_enquiries = enquiries.count_documents({'owner_id': ObjectId(owner_id)})
        recent_enquiries = list(enquiries.find(
            {'owner_id': ObjectId(owner_id)},
            sort=[('created_at', -1)],
            limit=5
        ))
        
        # Convert ObjectIds
        for enquiry in recent_enquiries:
            enquiry['_id'] = str(enquiry['_id'])
            enquiry['property_id'] = str(enquiry['property_id'])
        
        # Review statistics
        total_reviews = reviews.count_documents({'owner_id': ObjectId(owner_id)})
        average_rating = 0
        
        if total_reviews > 0:
            pipeline = [
                {
                    '$match': {
                        'owner_id': ObjectId(owner_id)
                    }
                },
                {
                    '$group': {
                        '_id': None,
                        'average_rating': {'$avg': '$rating'}
                    }
                }
            ]
            
            rating_result = list(reviews.aggregate(pipeline))
            if rating_result:
                average_rating = round(rating_result[0]['average_rating'], 1)
        
        return jsonify({
            'status': 'success',
            'analytics': {
                'total_properties': total_properties,
                'live_properties': live_properties,
                'total_enquiries': total_enquiries,
                'recent_enquiries': recent_enquiries,
                'total_reviews': total_reviews,
                'average_rating': average_rating
            }
        })
        
    except Exception as e:
        return jsonify({'status': 'error', 'message': str(e)})

@app.route('/api/owners/<owner_id>/subscription/upgrade', methods=['POST'])
def request_subscription_upgrade(owner_id):
    """Handle subscription upgrade request"""
    try:
        if not validate_owner_session(owner_id):
            return jsonify({'status': 'error', 'message': 'Unauthorized'})
        
        data = request.get_json()
        plan = data.get('plan')
        amount = data.get('amount')
        
        if not plan or not amount:
            return jsonify({'status': 'error', 'message': 'Plan and amount are required'})
        
        # Check if owner already has a pending subscription
        existing_pending = subscriptions.find_one({
            'owner_id': ObjectId(owner_id),
            'status': 'pending'
        })
        
        if existing_pending:
            return jsonify({
                'status': 'error',
                'message': 'You already have a pending subscription request'
            })
        
        # Create upgrade request
        subscription_data = {
            'owner_id': ObjectId(owner_id),
            'plan': plan,
            'amount': amount,
            'status': 'pending',
            'requested_at': get_current_ist_time(),
            'processed_at': None,
            'admin_notes': None
        }
        
        # Set properties allowed based on plan
        if plan == '1month':
            subscription_data['properties_allowed'] = 10
            subscription_data['duration_days'] = 30
        elif plan == '3month':
            subscription_data['properties_allowed'] = 25
            subscription_data['duration_days'] = 90
        elif plan == '12month':
            subscription_data['properties_allowed'] = 100
            subscription_data['duration_days'] = 365
        
        result = subscriptions.insert_one(subscription_data)
        
        # Send notification to admin (in a real app, this would trigger an email/notification)
        
        return jsonify({
            'status': 'success',
            'message': 'Upgrade request submitted! Our team will process it within 24 hours.',
            'subscription_id': str(result.inserted_id)
        })
        
    except Exception as e:
        return jsonify({'status': 'error', 'message': str(e)})
        
@app.route('/api/owners/<owner_id>/subscription/purchase', methods=['POST'])
def purchase_subscription(owner_id):
    try:
        if not validate_owner_session(owner_id):
            return jsonify({'status': 'error', 'message': 'Unauthorized'})
        data = request.get_json()
        plan = data.get('plan')
        amount = data.get('amount')
        utr_number = data.get('utr_number', '').strip()
        if not all([plan, amount, utr_number]):
            return jsonify({'status': 'error', 'message': 'All fields are required'})
        # Plan configuration
        plan_config = {
            '1month': {'duration_days': 30, 'properties_allowed': 10},
            '3month': {'duration_days': 90, 'properties_allowed': 25},
            '12month': {'duration_days': 365, 'properties_allowed': 100}
        }
        if plan not in plan_config:
            return jsonify({'status': 'error', 'message': 'Invalid plan selected'})
        # Create subscription record
        subscription_data = {
            'owner_id': ObjectId(owner_id),
            'plan': plan,
            'amount': amount,
            'utr_number': utr_number,
            'status': 'pending',
            'properties_allowed': plan_config[plan]['properties_allowed'],
            'duration_days': plan_config[plan]['duration_days'],
            'created_at': get_current_ist_time(),
            'updated_at': get_current_ist_time()
        }
        
        # Calculate expiry date (will be set when activated)
        # For now, we'll set it to None and calculate it when activated
        # Insert subscription
        result = subscriptions.insert_one(subscription_data)
        return jsonify({
            'status': 'success',
            'message': 'Payment submitted successfully! Please wait for admin confirmation.',
            'subscription_id': str(result.inserted_id)
        })
    except Exception as e:
        return jsonify({'status': 'error', 'message': str(e)})

# ======================= PROFILE MANAGEMENT ROUTES =======================

@app.route('/api/owners/<owner_id>/profile', methods=['GET'])
def get_owner_profile(owner_id):
    """Get owner profile data"""
    try:
        if not validate_owner_session(owner_id):
            return jsonify({'status': 'error', 'message': 'Unauthorized'})
        
        owner = owners.find_one({'_id': ObjectId(owner_id)})
        if not owner:
            return jsonify({'status': 'error', 'message': 'Owner not found'})
        
        profile_data = {
            'name': owner.get('name', ''),
            'email': owner.get('email', ''),
            'phone': owner.get('phone', ''),
            'whatsapp': owner.get('whatsapp', ''),
            'business': owner.get('business', ''),
            'address': owner.get('address', ''),
            'city': owner.get('city', ''),
            'state': owner.get('state', ''),
            'pincode': owner.get('pincode', ''),
            'bio': owner.get('bio', ''),
            'profilePhoto': owner.get('profile_photo', ''),
            'is_approved': owner.get('is_approved', False)
        }
        
        return jsonify({'status': 'success', 'profile': profile_data})
        
    except Exception as e:
        return jsonify({'status': 'error', 'message': str(e)})

@app.route('/api/owners/<owner_id>/request-email-otp', methods=['POST'])
def request_email_otp(owner_id):
    """Request OTP for email change"""
    try:
        if not validate_owner_session(owner_id):
            return jsonify({'status': 'error', 'message': 'Unauthorized'})
        
        data = request.get_json()
        new_email = data.get('email', '').strip().lower()
        
        if not new_email or not validate_email(new_email):
            return jsonify({'status': 'error', 'message': 'Valid email is required'})
        
        # Check if email already exists
        existing_owner = owners.find_one({'email': new_email})
        if existing_owner and str(existing_owner['_id']) != owner_id:
            return jsonify({'status': 'error', 'message': 'Email already in use'})
        
        # Generate OTP
        otp = str(random.randint(100000, 999999))
        
        # Store OTP
        otp_codes.delete_many({'email': new_email, 'type': 'email_change', 'owner_id': owner_id})
        otp_codes.insert_one({
            'email': new_email,
            'otp': otp,
            'type': 'email_change',
            'owner_id': owner_id,
            'expires': get_current_ist_time() + timedelta(minutes=10),
            'created_at': get_current_ist_time()
        })
        
        # Send OTP
        if send_email_otp(new_email, otp, "email verification"):
            return jsonify({'status': 'success', 'message': 'OTP sent to new email address'})
        else:
            return jsonify({'status': 'error', 'message': 'Failed to send OTP'})
        
    except Exception as e:
        return jsonify({'status': 'error', 'message': str(e)})

@app.route('/api/owners/<owner_id>/request-phone-otp', methods=['POST'])
def request_phone_otp(owner_id):
    """Request OTP for phone change"""
    try:
        if not validate_owner_session(owner_id):
            return jsonify({'status': 'error', 'message': 'Unauthorized'})
        
        data = request.get_json()
        new_phone = data.get('phone', '').strip()
        
        if not new_phone or not validate_phone(new_phone):
            return jsonify({'status': 'error', 'message': 'Valid phone number is required'})
        
        # Check if phone already exists
        existing_owner = owners.find_one({'phone': new_phone})
        if existing_owner and str(existing_owner['_id']) != owner_id:
            return jsonify({'status': 'error', 'message': 'Phone number already in use'})
        
        # For demo purposes, we'll send OTP to email since SMS requires additional setup
        owner = owners.find_one({'_id': ObjectId(owner_id)})
        if not owner:
            return jsonify({'status': 'error', 'message': 'Owner not found'})
        
        # Generate OTP
        otp = str(random.randint(100000, 999999))
        
        # Store OTP
        otp_codes.delete_many({'phone': new_phone, 'type': 'phone_change', 'owner_id': owner_id})
        otp_codes.insert_one({
            'phone': new_phone,
            'otp': otp,
            'type': 'phone_change',
            'owner_id': owner_id,
            'expires': get_current_ist_time() + timedelta(minutes=10),
            'created_at': get_current_ist_time()
        })
        
        # Send OTP to owner's email for phone verification
        if send_email_otp(owner['email'], otp, f"phone number change to {new_phone}"):
            return jsonify({'status': 'success', 'message': f'OTP sent to your email for phone verification'})
        else:
            return jsonify({'status': 'error', 'message': 'Failed to send OTP'})
        
    except Exception as e:
        return jsonify({'status': 'error', 'message': str(e)})

@app.route('/api/owners/<owner_id>/profile', methods=['PUT'])
def update_owner_profile(owner_id):
    try:
        if not validate_owner_session(owner_id):
            return jsonify({'status': 'error', 'message': 'Unauthorized'})
        
        # Handle both JSON and form data
        if request.content_type and request.content_type.startswith('multipart/form-data'):
            data = request.form.to_dict()
            files = request.files
        else:
            data = request.get_json() or {}
            files = None
        
        # Get current owner data to check for existing profile photo
        current_owner = owners.find_one({'_id': ObjectId(owner_id)})
        old_profile_photo = current_owner.get('profile_photo') if current_owner else None
        
        # Process profile photo if uploaded
        profile_photo_url = None
        if files and 'profile-photo' in files:
            file = files['profile-photo']
            if file and file.filename:
                # Delete old profile photo from Cloudinary if it exists
                if old_profile_photo:
                    try:
                        public_id = extract_public_id(old_profile_photo)
                        if public_id:
                            cloudinary.uploader.destroy(public_id)
                    except Exception as e:
                        pass
                
                # Upload new profile photo
                upload_result = cloudinary.uploader.upload(
                    file, 
                    folder=f'findnearpg/owners/{owner_id}/profile',
                    public_id=f'profile_{owner_id}',
                    overwrite=True,
                    resource_type='image'
                )
                profile_photo_url = upload_result['secure_url']
        
        # Update profile data
        update_data = {
            'name': data.get('name'),
            'email': data.get('email'),
            'phone': data.get('phone'),
            'whatsapp': data.get('whatsapp'),
            'business': data.get('business'),
            'address': data.get('address'),
            'city': data.get('city'),
            'state': data.get('state'),
            'pincode': data.get('pincode'),
            'bio': data.get('bio'),
            'updated_at': get_current_ist_time()
        }
        
        if profile_photo_url:
            update_data['profile_photo'] = profile_photo_url
        
        # Update in database
        result = owners.update_one(
            {'_id': ObjectId(owner_id)},
            {'$set': update_data}
        )
        
        if result.modified_count > 0 or result.matched_count > 0:
            return jsonify({
                'status': 'success', 
                'message': 'Profile updated successfully',
                'profile_photo': profile_photo_url
            })
        else:
            return jsonify({'status': 'error', 'message': 'No changes made'})
            
    except Exception as e:
        return jsonify({'status': 'error', 'message': str(e)})

@app.route('/api/owners/<owner_id>/profile', methods=['DELETE'])
def delete_owner_profile(owner_id):
    """Delete owner profile and all associated data"""
    try:
        if not validate_owner_session(owner_id):
            return jsonify({'status': 'error', 'message': 'Unauthorized'})
        
        data = request.get_json()
        password = data.get('password', '')
        
        if not password:
            return jsonify({'status': 'error', 'message': 'Password is required'})
        
        # Get owner and verify password
        owner = owners.find_one({'_id': ObjectId(owner_id)})
        if not owner:
            return jsonify({'status': 'error', 'message': 'Owner not found'})
        
        if not verify_password(password, owner.get('password', '')):
            return jsonify({'status': 'error', 'message': 'Invalid password'})
        
        # Delete all associated data
        # 1. Delete properties and their images from Cloudinary
        owner_properties = properties.find({'owner_id': ObjectId(owner_id)})
        for prop in owner_properties:
            if prop.get('image_urls'):
                try:
                    delete_images_from_cloudinary(prop['image_urls'])
                except Exception as e:
                    pass
            try:
                delete_property_folder_from_cloudinary(str(prop['_id']))
            except Exception as e:
                pass
        
        properties.delete_many({'owner_id': ObjectId(owner_id)})
        
        # 2. Delete profile photo from Cloudinary
        if owner.get('profile_photo'):
            try:
                public_id = extract_public_id(owner['profile_photo'])
                if public_id:
                    cloudinary.uploader.destroy(public_id)
            except Exception as e:
                pass
        
        # 3. Delete notifications
        notifications.delete_many({'owner_id': ObjectId(owner_id)})
        
        # 4. Delete messages/enquiries
        enquiries.delete_many({'owner_id': ObjectId(owner_id)})
        
        # 5. Delete reviews
        reviews.delete_many({'owner_id': ObjectId(owner_id)})
        
        # 6. Delete payments
        payments.delete_many({'owner_id': ObjectId(owner_id)})
        
        # 7. Delete OTP codes
        otp_codes.delete_many({'owner_id': owner_id})
        
        # 8. Delete owner profile
        result = owners.delete_one({'_id': ObjectId(owner_id)})
        
        if result.deleted_count > 0:
            # Clear session
            session.clear()
            return jsonify({'status': 'success', 'message': 'Profile deleted successfully'})
        else:
            return jsonify({'status': 'error', 'message': 'Failed to delete profile'})
        
    except Exception as e:
        return jsonify({'status': 'error', 'message': str(e)})

@app.route('/api/owners/<owner_id>/appeal', methods=['POST'])
def submit_owner_appeal(owner_id):
    """Submit appeal for suspended account"""
    try:
        if not validate_owner_session(owner_id):
            return jsonify({'status': 'error', 'message': 'Unauthorized'})
        
        data = request.get_json()
        appeal_message = data.get('appeal_message', '')
        
        if not appeal_message or len(appeal_message.strip()) < 20:
            return jsonify({'status': 'error', 'message': 'Please provide a detailed appeal message (minimum 20 characters)'})
        
        # Check if owner is suspended
        owner = owners.find_one({'_id': ObjectId(owner_id)})
        if not owner:
            return jsonify({'status': 'error', 'message': 'Owner not found'})
        
        if owner.get('status') != 'suspended':
            return jsonify({'status': 'error', 'message': 'Only suspended accounts can submit appeals'})
        
        # Check if appeal already exists
        if owner.get('appeal_message'):
            return jsonify({'status': 'error', 'message': 'An appeal has already been submitted. Please wait for admin response.'})
        
        # Update owner with appeal
        result = owners.update_one(
            {'_id': ObjectId(owner_id)},
            {
                '$set': {
                    'appeal_message': appeal_message.strip(),
                    'appeal_submitted_at': get_current_ist_time(),
                    'appeal_status': 'pending',
                    'updated_at': get_current_ist_time()
                }
            }
        )
        
        if result.modified_count:
            # Create notification for admin
            notifications.insert_one({
                'type': 'owner_appeal',
                'title': 'New Owner Appeal',
                'message': f'Owner {owner.get("name", "Unknown")} has submitted an appeal for account reactivation.',
                'data': {
                    'owner_id': str(owner['_id']),
                    'owner_name': owner.get('name', 'Unknown'),
                    'appeal_message': appeal_message.strip(),
                    'submitted_at': get_current_ist_time()
                },
                'created_at': get_current_ist_time(),
                'read': False
            })
            
            logger.info(f"Owner {owner_id} submitted appeal")
            return jsonify({
                'status': 'success',
                'message': 'Appeal submitted successfully. Admin will review and respond.'
            })
        else:
            return jsonify({
                'status': 'error',
                'message': 'Failed to submit appeal'
            })
            
    except Exception as e:
        logger.error(f"Error submitting owner appeal {owner_id}: {e}")
        return jsonify({'status': 'error', 'message': str(e)})

@app.route('/api/owners/<owner_id>/check-suspension', methods=['GET'])
def check_owner_suspension(owner_id):
    """Check owner suspension status"""
    try:
        if not validate_owner_session(owner_id):
            return jsonify({'status': 'error', 'message': 'Unauthorized'})
        
        owner = owners.find_one({'_id': ObjectId(owner_id)})
        if not owner:
            return jsonify({'status': 'error', 'message': 'Owner not found'})
        
        if owner.get('status') == 'suspended':
            return jsonify({
                'status': 'suspended',
                'suspension_reason': owner.get('suspension_reason', 'No reason provided'),
                'suspended_at': owner.get('suspended_at'),
                'suspended_by': owner.get('suspended_by', 'Admin'),
                'appeal_message': owner.get('appeal_message'),
                'appeal_status': owner.get('appeal_status'),
                'admin_response': owner.get('admin_response')
            })
        else:
            return jsonify({
                'status': 'active',
                'message': 'Account is active'
            })
            
    except Exception as e:
        logger.error(f"Error checking owner suspension {owner_id}: {e}")
        return jsonify({'status': 'error', 'message': str(e)})

# ======================= PUBLIC ROUTES (for contact owner functionality) =======================

@app.route('/api/properties/<property_id>/contact-owner', methods=['POST'])
def contact_owner(property_id):
    """Handle contact owner enquiry"""
    try:
        data = request.get_json()
        user_name = data.get('user_name', '').strip()
        user_email = data.get('user_email', '').strip()
        user_phone = data.get('user_phone', '').strip()
        message = data.get('message', '').strip()
        
        if not all([user_name, user_email, message]):
            return jsonify({'status': 'error', 'message': 'Name, email and message are required'})
        
        # Get property details
        property_data = properties.find_one({'_id': ObjectId(property_id)})
        if not property_data:
            return jsonify({'status': 'error', 'message': 'Property not found'})
        
        # Create enquiry record
        enquiry_data = {
            'property_id': ObjectId(property_id),
            'owner_id': property_data['owner_id'],
            'user_name': user_name,
            'user_email': user_email,
            'user_phone': user_phone,
            'message': message,
            'created_at': get_current_ist_time()
        }
        
        enquiry_result = enquiries.insert_one(enquiry_data)
        
        # Create notification for owner
        notification_data = {
            'owner_id': property_data['owner_id'],
            'property_id': ObjectId(property_id),
            'enquiry_id': enquiry_result.inserted_id,
            'type': 'enquiry',
            'message': f"New enquiry from {user_name} for {property_data['title']}",
            'read': False,
            'created_at': get_current_ist_time()
        }
        
        notifications.insert_one(notification_data)
        
        return jsonify({
            'status': 'success',
            'message': 'Your enquiry has been sent to the property owner!'
        })
        
    except Exception as e:
        return jsonify({'status': 'error', 'message': str(e)})


@app.route('/api/admin/activate-subscription/<subscription_id>', methods=['POST'])
def activate_subscription(subscription_id):
    """Activate subscription after payment verification"""
    try:
        # Find the subscription
        subscription = subscriptions.find_one({'_id': ObjectId(subscription_id)})
        if not subscription:
            return jsonify({'status': 'error', 'message': 'Subscription not found'})
        
        # Calculate expiry date if not present
        expires = subscription.get('expires')
        if not expires:
            duration_days = subscription.get('duration_days', 30)
            created_at = subscription.get('created_at', get_current_ist_time())
            expires = created_at + timedelta(days=duration_days)
        
        # Update subscription status to active
        result = subscriptions.update_one(
            {'_id': ObjectId(subscription_id)},
            {
                '$set': {
                    'status': 'active',
                    'expires': expires,
                    'activated_at': get_current_ist_time(),
                    'updated_at': get_current_ist_time()
                }
            }
        )
        
        if result.modified_count > 0:
            # Create notification for the owner
            if subscription.get('owner_id'):
                # Get owner details
                owner_data = owners.find_one({'_id': ObjectId(subscription['owner_id'])})
                if owner_data:
                    # Get subscription plan details
                    plan_name = subscription.get('plan_name', 'Subscription Plan')
                    duration_days = subscription.get('duration_days', 30)
                    
                    notification_data = {
                        'owner_id': str(subscription['owner_id']),
                        'type': 'subscription_activated',
                        'title': 'Subscription Activated',
                        'message': f'Your {plan_name} subscription has been activated successfully. It will expire on {expires.strftime("%B %d, %Y")}.',
                        'data': {
                            'subscription_id': str(subscription_id),
                            'plan_name': plan_name,
                            'duration_days': duration_days,
                            'expires': expires.isoformat(),
                            'activated_at': get_current_ist_time().isoformat()
                        },
                        'created_at': get_current_ist_time(),
                        'read': False
                    }
                    notifications.insert_one(notification_data)
            
            return jsonify({
                'status': 'success',
                'message': 'Subscription activated successfully',
                'expires': expires.isoformat()
            })
        else:
            return jsonify({'status': 'error', 'message': 'Failed to activate subscription'})
            
    except Exception as e:
        return jsonify({'status': 'error', 'message': str(e)})


@app.route('/api/admin/pending-subscriptions', methods=['GET'])
def get_pending_subscriptions():
    """Get all pending subscriptions for admin review"""
    try:
        pending_subscriptions = list(subscriptions.find(
            {'status': {'$in': ['pending', 'PENDING']}},
            sort=[('created_at', -1)]
        ))
        
        for sub in pending_subscriptions:
            sub['_id'] = str(sub['_id'])
            sub['owner_id'] = str(sub['owner_id'])
            if 'created_at' in sub:
                sub['created_at'] = sub['created_at'].isoformat()
            if 'updated_at' in sub:
                sub['updated_at'] = sub['updated_at'].isoformat()
        
        return jsonify({
            'status': 'success',
            'subscriptions': pending_subscriptions
        })
        
    except Exception as e:
        return jsonify({'status': 'error', 'message': str(e)})


@app.route('/api/admin/fix-subscriptions', methods=['POST'])
def fix_subscriptions():
    """Fix existing subscriptions by setting proper status and expiry dates"""
    try:
        # Find all subscriptions that need fixing
        all_subscriptions = list(subscriptions.find({}))
        fixed_count = 0
        
        for sub in all_subscriptions:
            sub_id = sub['_id']
            current_status = sub.get('status', '')
            expires = sub.get('expires')
            
            # If status is uppercase, convert to lowercase
            if current_status in ['ACTIVE', 'PENDING', 'EXPIRED']:
                new_status = current_status.lower()
                subscriptions.update_one(
                    {'_id': sub_id},
                    {'$set': {'status': new_status}}
                )
                fixed_count += 1
            
            # If no expiry date, calculate it
            if not expires and sub.get('duration_days'):
                duration_days = sub.get('duration_days', 30)
                created_at = sub.get('created_at', get_current_ist_time())
                new_expires = created_at + timedelta(days=duration_days)
                subscriptions.update_one(
                    {'_id': sub_id},
                    {'$set': {'expires': new_expires}}
                )
                fixed_count += 1
        
        return jsonify({
            'status': 'success',
            'message': f'Fixed {fixed_count} subscription records',
            'total_subscriptions': len(all_subscriptions)
        })
        
    except Exception as e:
        return jsonify({'status': 'error', 'message': str(e)})


@app.route('/api/admin/featured-properties', methods=['GET'])
def get_featured_properties_admin():
    """Get all featured property requests for admin review"""
    try:
        # Get all properties with featured requests
        featured_requests = list(properties.find({
            '$or': [
                {'featured_requested': True},
                {'isfeatured': True}
            ]
        }).sort('created_at', -1))
        
        # Convert ObjectIds and add owner info
        for prop in featured_requests:
            prop['_id'] = str(prop['_id'])
            prop['owner_id'] = str(prop['owner_id'])
            
            # Get owner info
            owner = owners.find_one({'_id': ObjectId(prop['owner_id'])})
            if owner:
                prop['owner_name'] = owner.get('name', 'Unknown')
                prop['owner_email'] = owner.get('email', '')
                prop['owner_phone'] = owner.get('phone', '')
                prop['owner_approved'] = owner.get('is_approved', False)
        
        return jsonify({
            'status': 'success',
            'featured_properties': featured_requests
        })
        
    except Exception as e:
        return jsonify({'status': 'error', 'message': str(e)}), 500


@app.route('/api/admin/featured-properties/<property_id>/approve', methods=['POST'])
def approve_featured_property(property_id):
    """Approve a featured property request"""
    try:
        data = request.get_json()
        approved = data.get('approved', True)
        
        # Update property featured status
        update_data = {
            'isfeatured': approved,
            'featured_approved': approved,
            'featured_requested': False,  # Clear request
            'updated_at': get_current_ist_time()
        }
        
        if approved:
            update_data['featured_approved_at'] = get_current_ist_time()
        
        result = properties.update_one(
            {'_id': ObjectId(property_id)},
            {'$set': update_data}
        )
        
        if result.modified_count > 0:
            # Get property and owner info for notification
            property_obj = properties.find_one({'_id': ObjectId(property_id)})
            if property_obj and property_obj.get('owner_id'):
                owner = owners.find_one({'_id': property_obj['owner_id']})
                if owner:
                    # Create notification for owner
                    notification_data = {
                        'owner_id': property_obj['owner_id'],
                        'type': 'featured_approval' if approved else 'featured_rejection',
                        'title': f'Featured Property {"Approved" if approved else "Rejected"}',
                        'message': f'Your property "{property_obj.get("title", "Property")}" has been {"approved" if approved else "rejected"} for featured listing.',
                        'property_id': property_id,
                        'read': False,
                        'created_at': get_current_ist_time()
                    }
                    notifications.insert_one(notification_data)
            
            return jsonify({
                'status': 'success',
                'message': f'Property {"approved" if approved else "rejected"} for featured listing'
            })
        else:
            return jsonify({'status': 'error', 'message': 'Property not found'}), 404
            
    except Exception as e:
        return jsonify({'status': 'error', 'message': str(e)}), 500


@app.route('/api/admin/featured-properties/<property_id>/reject', methods=['POST'])
def reject_featured_property(property_id):
    """Reject a featured property request"""
    try:
        data = request.get_json()
        reason = data.get('reason', 'Admin review required')
        
        # Update property featured status
        result = properties.update_one(
            {'_id': ObjectId(property_id)},
            {
                '$set': {
                    'isfeatured': False,
                    'featured_approved': False,
                    'featured_requested': False,
                    'featured_rejection_reason': reason,
                    'updated_at': get_current_ist_time()
                }
            }
        )
        
        if result.modified_count > 0:
            # Get property and owner info for notification
            property_obj = properties.find_one({'_id': ObjectId(property_id)})
            if property_obj and property_obj.get('owner_id'):
                owner = owners.find_one({'_id': property_obj['owner_id']})
                if owner:
                    # Create notification for owner
                    notification_data = {
                        'owner_id': property_obj['owner_id'],
                        'type': 'featured_rejection',
                        'title': 'Featured Property Rejected',
                        'message': f'Your property "{property_obj.get("title", "Property")}" has been rejected for featured listing. Reason: {reason}',
                        'property_id': property_id,
                        'read': False,
                        'created_at': get_current_ist_time()
                    }
                    notifications.insert_one(notification_data)
            
            return jsonify({
                'status': 'success',
                'message': 'Property rejected for featured listing'
            })
        else:
            return jsonify({'status': 'error', 'message': 'Property not found'}), 404
            
    except Exception as e:
        return jsonify({'status': 'error', 'message': str(e)}), 500


@app.route('/api/admin/properties/<property_id>/verify', methods=['POST'])
def verify_property(property_id):
    """Verify property by admin"""
    try:
        # Check if property exists
        property_obj = properties.find_one({'_id': ObjectId(property_id)})
        
        if not property_obj:
            return jsonify({'status': 'error', 'message': 'Property not found'}), 404
        
        # Update property verification status
        result = properties.update_one(
            {'_id': ObjectId(property_id)},
            {
                '$set': {
                    'is_verified': True,
                    'verified_at': get_current_ist_time(),
                    'updated_at': get_current_ist_time()
                }
            }
        )
        
        if result.modified_count > 0:
            # Create notification for property owner
            owner_id = property_obj.get('owner_id')
            if owner_id:
                notification_data = {
                    'owner_id': owner_id,
                    'property_id': ObjectId(property_id),
                    'type': 'property_verification',
                    'title': 'Property Verified',
                    'message': f'Your property "{property_obj.get("title", "Property")}" has been verified by admin. You can now make it live.',
                    'read': False,
                    'created_at': get_current_ist_time()
                }
                notifications.insert_one(notification_data)
            
            return jsonify({
                'status': 'success', 
                'message': 'Property verified successfully'
            })
        else:
            return jsonify({'status': 'error', 'message': 'Failed to verify property'}), 500
            
    except Exception as e:
        return jsonify({'status': 'error', 'message': str(e)}), 500


@app.route('/api/admin/properties/<property_id>/unverify', methods=['POST'])
def unverify_property(property_id):
    """Unverify property by admin"""
    try:
        # Check if property exists
        property_obj = properties.find_one({'_id': ObjectId(property_id)})
        
        if not property_obj:
            return jsonify({'status': 'error', 'message': 'Property not found'}), 404
        
        # Update property verification status
        result = properties.update_one(
            {'_id': ObjectId(property_id)},
            {
                '$set': {
                    'is_verified': False,
                    'unverified_at': get_current_ist_time(),
                    'updated_at': get_current_ist_time()
                }
            }
        )
        
        if result.modified_count > 0:
            # Create notification for property owner
            owner_id = property_obj.get('owner_id')
            if owner_id:
                notification_data = {
                    'owner_id': owner_id,
                    'property_id': ObjectId(property_id),
                    'type': 'property_unverification',
                    'title': 'Property Verification Removed',
                    'message': f'Your property "{property_obj.get("title", "Property")}" verification has been removed by admin.',
                    'read': False,
                    'created_at': get_current_ist_time()
                }
                notifications.insert_one(notification_data)
            
            return jsonify({
                'status': 'success', 
                'message': 'Property verification removed successfully'
            })
        else:
            return jsonify({'status': 'error', 'message': 'Failed to remove property verification'}), 500
            
    except Exception as e:
        return jsonify({'status': 'error', 'message': str(e)}), 500

# ======================= UTILITY API ROUTES =======================

@app.route('/api/properties/similar/<property_id>')
def api_similar_properties(property_id):
    """Return up to 4 similar properties"""
    try:
        main = properties.find_one({'_id': ObjectId(property_id)})
        if not main:
            return jsonify(status='error', message='Property not found'), 404

        # Build similarity query
        query = {
            'city': main.get('city', ''),
            'type': main.get('type', ''),
            'status': {'$in': ['live', 'approved']},
            '_id': {'$ne': ObjectId(property_id)}
        }

        cursor = properties.find(query).sort('created_at', -1).limit(4)
        result = []
        for prop in cursor:
            # Check if owner is active
            owner = owners.find_one({'_id': prop.get('owner_id')}) if prop.get('owner_id') else None
            if not owner or owner.get('status') != 'active':
                continue
            # Convert ObjectId to string and include needed fields for client
            for k in ['_id', 'owner_id']:
                if k in prop:
                    prop[k] = str(prop[k])
            prop.setdefault('average_rating', 0)
            prop.setdefault('total_reviews', 0)
            prop.setdefault('image_urls', [])
            prop.setdefault('title', 'PG')
            prop.setdefault('price', 0)
            prop.setdefault('location', '')
            prop.setdefault('city', '')
            prop.setdefault('type', '')
            prop.setdefault('room_sharing', 'Single')
            prop.setdefault('gender_preference', 'Any')
            result.append(prop)
        return jsonify(status='success', properties=result)
    except Exception as e:
        return jsonify(status='error', message='Server error'), 500

# ======================= USER ROUTES (kept minimal for compatibility) =======================

@app.route('/user/login')
def user_login_page():
    return render_template('user_login.html')

@app.route('/api/users/login', methods=['POST'])
def api_user_login():
    data = request.get_json()
    email = data.get('email', '').strip().lower()
    phone = data.get('phone', '').strip()
    password = data.get('password', '')
    if not email or not phone or not password:
        return jsonify({'status': 'error', 'message': 'Email, phone, and password are required'}), 400
    user = users.find_one({'email': email})
    if not user:
        return jsonify({'status': 'error', 'message': 'No account found with this email.'}), 401
    if user.get('phone', '') != phone:
        return jsonify({'status': 'error', 'message': 'Phone number does not match our records.'}), 401
    if not verify_password(password, user['password']):
        return jsonify({'status': 'error', 'message': 'Incorrect password.'}), 401
    session['user_id'] = str(user['_id'])
    user_data = {
        'name': user.get('name', ''),
        'email': user.get('email', ''),
        'phone': user.get('phone', '')
    }
    return jsonify({'status': 'success', 'message': 'Login successful', 'user': user_data, 'user_id': str(user['_id'])})

@app.route('/api/users/logout', methods=['POST'])
def api_user_logout():
    session.pop('user_id', None)
    return jsonify({'status': 'success', 'message': 'Logged out successfully'})

@app.route('/api/users/profile')
def api_user_profile():
    user_id = session.get('user_id')
    if not user_id:
        return jsonify({'status': 'error', 'message': 'Not logged in'}), 401
    user = users.find_one({'_id': ObjectId(user_id)})
    if not user:
        return jsonify({'status': 'error', 'message': 'User not found'}), 404
    profile = {
        'name': user.get('name', ''),
        'email': user.get('email', ''),
        'phone': user.get('phone', '')
    }
    return jsonify({'status': 'success', 'user': profile})


@app.route('/submit_contact', methods=['POST'])
def submit_contact():
    """Submit contact form"""
    try:
        # Check if user is logged in
        user_id = session.get('user_id')
        if not user_id:
            return jsonify({"status": "error", "message": "Please login to contact the owner"}), 401
        
        # Get user details
        user = users.find_one({"_id": ObjectId(user_id)})
        if not user:
            return jsonify({"status": "error", "message": "User not found"}), 404
        
        data = request.form
        message = data.get('message', '').strip()
        property_id = data.get('property_id', '').strip()

        # Validation
        if not all([message, property_id]):
            return jsonify({"status": "error", "message": "Please fill all required fields"}), 400

        # Get property details
        property_obj = properties.find_one({"_id": ObjectId(property_id)})
        if not property_obj:
            return jsonify({"status": "error", "message": "Property not found"}), 404

        # Save enquiry with correct owner_id
        enquiry_data = {
            "property_id": ObjectId(property_id),
            "owner_id": property_obj['owner_id'],
            "user_id": ObjectId(user_id),
            "user_name": user.get('name', 'User'),
            "user_email": user.get('email', ''),
            "user_phone": user.get('phone', ''),
            "message": message,
            "created_at": get_current_ist_time()
        }
        enquiry_result = enquiries.insert_one(enquiry_data)

        # Create notification for owner
        notification_data = {
            "owner_id": property_obj['owner_id'],
            "property_id": ObjectId(property_id),
            "enquiry_id": enquiry_result.inserted_id,
            "user_name": user.get('name', 'User'),
            "message": f"You have a new enquiry from {user.get('name', 'User')}",
            "type": "enquiry",
            "read": False,
            "created_at": get_current_ist_time()
        }
        notifications.insert_one(notification_data)

        return jsonify({"status": "success", "message": "Message sent successfully!"})

    except Exception as e:
        return jsonify({"status": "error", "message": "Failed to send message"}), 500


@app.route('/submit_review', methods=['POST'])
def submit_review():
    """Submit review for property"""
    try:
        # Check if user is logged in
        user_id = session.get('user_id')
        if not user_id:
            return jsonify({"status": "error", "message": "Please login to submit a review"}), 401
        # Get user details
        user = users.find_one({"_id": ObjectId(user_id)})
        if not user:
            return jsonify({"status": "error", "message": "User not found"}), 404
        data = request.form
        property_id = data.get('property_id')
        rating = int(data.get('rating', 0))
        title = data.get('title', '').strip()
        comment = data.get('comment', '').strip()
        if not all([property_id, rating, title, comment]):
            return jsonify({"status": "error", "message": "Please fill all required fields"}), 400
        if rating < 1 or rating > 5:
            return jsonify({"status": "error", "message": "Invalid rating"}), 400
        # Get property details
        property_obj = properties.find_one({"_id": ObjectId(property_id)})
        if not property_obj:
            return jsonify({"status": "error", "message": "Property not found"}), 404
        # Always set owner_id from property
        owner_id = property_obj.get('owner_id')
        # Create review data
        review_data = {
            "_id": ObjectId(),
            "property_id": ObjectId(property_id),
            "owner_id": owner_id,  # Always correct owner
            "user_id": ObjectId(user_id),
            "rating": rating,
            "title": title,
            "comment": comment,
            "user_name": user.get('name', 'Anonymous User'),
            "user_email": user.get('email', ''),
            "user_phone": user.get('phone', ''),
            "user_avatar": f"https://ui-avatars.com/api/?name={user.get('name', 'User')}&background=ffc107&color=000&size=60",
            "created_at": get_current_ist_time(),
            "owner_reply": None,
            "owner_reply_date": None,
            "is_verified": True
        }
        # Save review to reviews collection
        reviews.insert_one(review_data)
        # Update property with review count and average rating
        all_property_reviews = list(reviews.find({"property_id": ObjectId(property_id)}))
        if all_property_reviews:
            total_rating = sum(review.get('rating', 0) for review in all_property_reviews)
            average_rating = round(total_rating / len(all_property_reviews), 1)
            properties.update_one(
                {"_id": ObjectId(property_id)},
                {
                    "$set": {
                        "average_rating": average_rating,
                        "total_reviews": len(all_property_reviews),
                        "updated_at": get_current_ist_time()
                    }
                }
            )
        # Create notification for owner
        if owner_id:
            notification_data = {
                "owner_id": owner_id,
                "property_id": ObjectId(property_id),
                "user_name": user.get('name', 'User'),
                "message": f"New review from {user.get('name', 'User')}: {title}",
                "type": "review",
                "read": False,
                "created_at": get_current_ist_time()
            }
            notifications.insert_one(notification_data)
        return jsonify({
            "status": "success",
            "message": "Review submitted successfully!"
        })
    except Exception as e:
        return jsonify({"status": "error", "message": "Failed to submit review"}), 500



@app.route('/api/owners/<owner_id>/properties/<property_id>/status', methods=['PUT'])
def update_property_status(owner_id, property_id):
    """Update property live status (live, stopped, pending)"""
    try:
        if not validate_owner_session(owner_id):
            return jsonify({'status': 'error', 'message': 'Unauthorized'})
        data = request.get_json()
        new_status = data.get('status')
        if new_status not in ['live', 'stopped', 'pending']:
            return jsonify({'status': 'error', 'message': 'Invalid status'})
        result = properties.update_one(
            {'_id': ObjectId(property_id), 'owner_id': ObjectId(owner_id)},
            {'$set': {'status': new_status, 'updated_at': get_current_ist_time()}}
        )
        if result.modified_count > 0:
            return jsonify({'status': 'success', 'message': 'Property status updated'})
        else:
            return jsonify({'status': 'error', 'message': 'Property not found or not updated'})
    except Exception as e:
        return jsonify({'status': 'error', 'message': str(e)})

@app.route('/api/owners/<owner_id>/properties/<property_id>/request-featured', methods=['POST'])
def request_featured_status(owner_id, property_id):
    """Request featured status for a property"""
    try:
        if not validate_owner_session(owner_id):
            return jsonify({'status': 'error', 'message': 'Unauthorized'})
        
        # Check if property exists and belongs to owner
        property_obj = properties.find_one({
            '_id': ObjectId(property_id), 
            'owner_id': ObjectId(owner_id)
        })
        
        if not property_obj:
            return jsonify({'status': 'error', 'message': 'Property not found'}), 404
        
        # Check if already featured or requested
        if property_obj.get('isfeatured', False) and property_obj.get('featured_approved', False):
            return jsonify({'status': 'error', 'message': 'Property is already featured'})
        
        if property_obj.get('featured_requested', False):
            return jsonify({'status': 'error', 'message': 'Featured request already pending'})
        
        # Update property to request featured status
        result = properties.update_one(
            {'_id': ObjectId(property_id), 'owner_id': ObjectId(owner_id)},
            {
                '$set': {
                    'featured_requested': True,
                    'featured_requested_at': get_current_ist_time(),
                    'updated_at': get_current_ist_time()
                }
            }
        )
        
        if result.modified_count > 0:
            return jsonify({
                'status': 'success', 
                'message': 'Featured request submitted successfully. Admin will review your property.'
            })
        else:
            return jsonify({'status': 'error', 'message': 'Failed to submit featured request'}), 500
            
    except Exception as e:
        return jsonify({'status': 'error', 'message': str(e)}), 500

# Owner Dashboard utilities



def compress_image(image_data, max_size=(1024, 768), quality=85):
    """Compress image to reduce file size"""
    try:
        img = Image.open(io.BytesIO(image_data))
        img.thumbnail(max_size, Image.Resampling.LANCZOS)
        
        output = io.BytesIO()
        if img.mode in ("RGBA", "P"):
            img = img.convert("RGB")
        img.save(output, format='JPEG', quality=quality, optimize=True)
        return output.getvalue()
    except Exception as e:
        return image_data



# ======================= MAIN ROUTES =======================

@app.route('/Owner/login')
def owner_dashboard_login_page():
    """Owner login page"""
    return render_template('Owner/owner_login.html')



@app.route('/Owner/signup')
def owner_signup_page():
    """Owner signup page"""
    return render_template('Owner/owner_signup.html')



@app.route('/api/owners/logout', methods=['POST'])
def owner_logout():
    """Handle owner logout"""
    try:
        session.pop('owner_id', None)
        session.pop('owner_email', None)
        session.pop('owner_name', None)
        return jsonify({'status': 'success', 'message': 'Logged out successfully'})
    except Exception as e:
        return jsonify({'status': 'error', 'message': 'Logout failed'})

@app.route('/Owner/owner_dashboard')
def owner_dashboard_page():
    """Owner dashboard page"""
    return render_template('Owner/owner_dashboard.html')



# Cloudinary configuration
cloudinary.config(
    cloud_name=app.config.get('CLOUDINARY_CLOUD_NAME'),
    api_key=app.config.get('CLOUDINARY_API_KEY'),
    api_secret=app.config.get('CLOUDINARY_API_SECRET'),
    secure=True
)

@app.route('/api/owners/<owner_id>/verify-email-otp', methods=['POST'])
def verify_email_otp(owner_id):
    """Verify OTP for email change during profile update"""
    try:
        data = request.get_json()
        email = data.get('email', '').strip().lower()
        otp = data.get('otp', '').strip()
        if not email or not otp:
            return jsonify({'status': 'error', 'message': 'Email and OTP are required'})
        # Find OTP record
        otp_record = otp_codes.find_one({
            'email': email,
            'otp': otp,
            'type': 'email_change',
            'expires': {'$gt': get_current_ist_time()}
        })
        if not otp_record:
            return jsonify({'status': 'error', 'message': 'Invalid or expired OTP'})
        return jsonify({'status': 'success', 'message': 'OTP verified successfully'})
    except Exception as e:
        return jsonify({'status': 'error', 'message': str(e)})

# ... existing code ...

@app.route('/api/feedback', methods=['POST'])
def feedback():
    """Handle feedback submissions"""
    try:
        data = request.get_json()
        name = data.get('name', '').strip()
        email = data.get('email', '').strip()
        message = data.get('message', '').strip()
        if not name or not email or not message:
            return jsonify({'status': 'error', 'message': 'All fields are required.'}), 400
        # Compose email
        subject = f"FindNearPg Feedback from {name}"
        body = f"Name: {name}\nEmail: {email}\n\nMessage:\n{message}"
        # Send email (reuse your email logic)
        try:
            import smtplib
            from email.mime.text import MIMEText
            from email.mime.multipart import MIMEMultipart
            msg = MIMEMultipart()
            msg['From'] = EMAIL_USER
            msg['To'] = 'findnearpg@gmail.com'
            msg['Subject'] = subject
            msg.attach(MIMEText(body, 'plain'))
            server = smtplib.SMTP(EMAIL_HOST, EMAIL_PORT)
            server.starttls()
            server.login(EMAIL_USER, EMAIL_PASSWORD)
            server.sendmail(EMAIL_USER, 'findnearpg@gmail.com', msg.as_string())
            server.quit()
        except Exception as e:
            return jsonify({'status': 'error', 'message': f'Failed to send email: {str(e)}'}), 500
        return jsonify({'status': 'success'})
    except Exception as e:
        return jsonify({'status': 'error', 'message': str(e)}), 500

@app.route('/api/users/verify-otp', methods=['POST'])
def verify_user_otp():
    try:
        data = request.get_json()
        email = data.get('email', '').strip().lower()
        phone = data.get('phone', '').strip()
        otp = data.get('otp', '').strip()
        purpose = data.get('purpose', 'login')
        if not email or not phone or not otp:
            return jsonify({'status': 'error', 'message': 'Email, phone, and OTP are required'}), 400
        user = users.find_one({'email': email})
        if not user or user.get('phone', '') != phone:
            return jsonify({'status': 'error', 'message': 'No account found with this email and phone combination.'}), 404
        otp_record = otp_codes.find_one({
            'email': email,
            'otp': otp,
            'type': purpose,
            'expires': {'$gt': get_current_ist_time()}
        })
        if not otp_record:
            return jsonify({'status': 'error', 'message': 'Invalid or expired OTP'}), 400
        if purpose == 'login':
            session['user_id'] = str(user['_id'])
            otp_codes.delete_one({'_id': otp_record['_id']})
            return jsonify({'status': 'success', 'message': 'Login successful', 'user': {
                'name': user.get('name', ''),
                'email': user.get('email', ''),
                'phone': user.get('phone', '')
            }, 'user_id': str(user['_id'])})
        elif purpose == 'password_reset':
            return jsonify({'status': 'success', 'message': 'OTP verified'})
        else:
            return jsonify({'status': 'error', 'message': 'Invalid purpose'}), 400
    except Exception as e:
        return jsonify({'status': 'error', 'message': str(e)}), 500

@app.route('/api/users/forgot-password', methods=['POST'])
def user_forgot_password():
    try:
        data = request.get_json()
        email = data.get('email', '').strip().lower()
        phone = data.get('phone', '').strip()
        if not email or not phone:
            return jsonify({'status': 'error', 'message': 'Email and phone are required'}), 400
        user = users.find_one({'email': email})
        if not user or user.get('phone', '') != phone:
            return jsonify({'status': 'error', 'message': 'No account found with this email and phone combination.'}), 404
        otp = str(random.randint(100000, 999999))
        otp_codes.delete_many({'email': email, 'type': 'password_reset'})
        otp_codes.insert_one({
            'email': email,
            'otp': otp,
            'type': 'password_reset',
            'user_id': user['_id'],
            'expires': get_current_ist_time() + timedelta(minutes=10),
            'created_at': get_current_ist_time()
        })
        if send_email_otp(email, otp, 'user password reset'):
            return jsonify({'status': 'success', 'message': 'Password reset OTP sent to your email'})
        else:
            return jsonify({'status': 'error', 'message': 'Failed to send OTP. Please try again.'})
    except Exception as e:
        return jsonify({'status': 'error', 'message': str(e)}), 500

@app.route('/api/users/reset-password', methods=['POST'])
def user_reset_password():
    try:
        data = request.get_json()
        email = data.get('email', '').strip().lower()
        phone = data.get('phone', '').strip()
        otp = data.get('otp', '').strip()
        new_password = data.get('new_password', '')
        if not email or not phone or not otp or not new_password:
            return jsonify({'status': 'error', 'message': 'All fields are required'}), 400
        user = users.find_one({'email': email})
        if not user or user.get('phone', '') != phone:
            return jsonify({'status': 'error', 'message': 'No account found with this email and phone combination.'}), 404
        otp_record = otp_codes.find_one({
            'email': email,
            'otp': otp,
            'type': 'password_reset',
            'expires': {'$gt': get_current_ist_time()}
        })
        if not otp_record:
            return jsonify({'status': 'error', 'message': 'Invalid or expired OTP'}), 400
        if len(new_password) < 8:
            return jsonify({'status': 'error', 'message': 'Password must be at least 8 characters long'}), 400
        users.update_one(
            {'_id': user['_id']},
            {'$set': {'password': hash_password(new_password), 'updated_at': get_current_ist_time()}}
        )
        otp_codes.delete_many({'email': email, 'type': 'password_reset'})
        return jsonify({'status': 'success', 'message': 'Password reset successfully'})
    except Exception as e:
        return jsonify({'status': 'error', 'message': str(e)}), 500

@app.route('/api/users/send-signup-otp', methods=['POST'])
def send_user_signup_otp():
    try:
        data = request.get_json()
        name = data.get('name', '').strip()
        phone = data.get('phone', '').strip()
        email = data.get('email', '').strip().lower()
        password = data.get('password', '')
        # Validation
        if not all([name, phone, email, password]):
            return jsonify({'status': 'error', 'message': 'All fields are required'})
        if not validate_email(email):
            return jsonify({'status': 'error', 'message': 'Invalid email format'})
        if not validate_phone(phone):
            return jsonify({'status': 'error', 'message': 'Invalid phone number format'})
        if len(password) < 8:
            return jsonify({'status': 'error', 'message': 'Password must be at least 8 characters long'})
        # Check if email or phone already exists in users
        if users.find_one({'email': email}):
            return jsonify({'status': 'error', 'message': f'The email {email} is already registered. Please use a different email or login.'})
        if users.find_one({'phone': phone}):
            return jsonify({'status': 'error', 'message': f'The phone number {phone} is already registered. Please use a different phone or login.'})
        # Generate OTP
        otp = str(random.randint(100000, 999999))
        # Store OTP with user data temporarily
        otp_codes.delete_many({'email': email, 'type': 'user_signup'})
        otp_codes.insert_one({
            'email': email,
            'otp': otp,
            'type': 'user_signup',
            'user_data': {
                'name': name,
                'phone': phone,
                'email': email,
                'password': hash_password(password)
            },
            'expires': get_current_ist_time() + timedelta(minutes=10),
            'created_at': get_current_ist_time()
        })
        # Send OTP email
        if send_email_otp(email, otp, "account registration"):
            return jsonify({'status': 'success', 'message': 'OTP sent to your email'})
        else:
            return jsonify({'status': 'error', 'message': 'Failed to send OTP. Please try again.'})
    except Exception as e:
        return jsonify({'status': 'error', 'message': str(e)})

@app.route('/api/users/verify-signup-otp', methods=['POST'])
def verify_user_signup_otp():
    try:
        data = request.get_json()
        email = data.get('email', '').strip().lower()
        otp = data.get('otp', '').strip()
        if not email or not otp:
            return jsonify({'status': 'error', 'message': 'Email and OTP are required'})
        # Find OTP record
        otp_record = otp_codes.find_one({
            'email': email,
            'otp': otp,
            'type': 'user_signup',
            'expires': {'$gt': get_current_ist_time()}
        })
        if not otp_record:
            return jsonify({'status': 'error', 'message': 'Invalid or expired OTP'})
        # Create user account
        user_data = otp_record['user_data']
        user_doc = {
            'name': user_data['name'],
            'email': user_data['email'],
            'phone': user_data['phone'],
            'password': user_data['password'],
            'created_at': get_current_ist_time(),
            'updated_at': get_current_ist_time()
        }
        users.insert_one(user_doc)
        # Delete OTP record
        otp_codes.delete_one({'_id': otp_record['_id']})
        return jsonify({'status': 'success', 'message': 'Account created successfully! You can now login.'})
    except Exception as e:
        return jsonify({'status': 'error', 'message': str(e)})

@app.route('/api/users/send-otp', methods=['POST'])
def send_user_otp():
    try:
        data = request.get_json()
        email = data.get('email', '').strip().lower()
        phone = data.get('phone', '').strip()
        if not email or not phone:
            return jsonify({'status': 'error', 'message': 'Email and phone are required'}), 400
        user = users.find_one({'email': email})
        if not user or user.get('phone', '') != phone:
            return jsonify({'status': 'error', 'message': 'No account found with this email and phone combination.'}), 404
        otp = str(random.randint(100000, 999999))
        otp_codes.delete_many({'email': email, 'type': 'login'})
        otp_codes.insert_one({
            'email': email,
            'otp': otp,
            'type': 'login',
            'user_id': user['_id'],
            'expires': get_current_ist_time() + timedelta(minutes=10),
            'created_at': get_current_ist_time()
        })
        if send_email_otp(email, otp, 'user login'):
            return jsonify({'status': 'success', 'message': 'OTP sent to your email'})
        else:
            return jsonify({'status': 'error', 'message': 'Failed to send OTP. Please try again.'})
    except Exception as e:
        return jsonify({'status': 'error', 'message': str(e)}), 500

@app.route('/api/users/change-password', methods=['POST'])
def change_user_password():
    """Change user password"""
    try:
        data = request.get_json()
        current_password = data.get('currentPassword', '').strip()
        new_password = data.get('newPassword', '').strip()
        confirm_password = data.get('confirmPassword', '').strip()
        
        # Validate input
        if not current_password or not new_password or not confirm_password:
            return jsonify({'success': False, 'message': 'All fields are required'}), 400
        
        if new_password != confirm_password:
            return jsonify({'success': False, 'message': 'New password and confirm password do not match'}), 400
        
        if len(new_password) < 6:
            return jsonify({'success': False, 'message': 'New password must be at least 6 characters long'}), 400
        
        # Check if user is logged in
        user_id = session.get('user_id')
        if not user_id:
            return jsonify({'success': False, 'message': 'Please log in to change your password'}), 401
        
        # Get user from database
        user = users.find_one({'_id': ObjectId(user_id)})
        if not user:
            return jsonify({'success': False, 'message': 'User not found'}), 404
        
        # Verify current password
        if not verify_password(current_password, user.get('password', '')):
            return jsonify({'success': False, 'message': 'Current password is incorrect'}), 400
        
        # Hash new password
        hashed_new_password = hash_password(new_password)
        
        # Update password in database
        result = users.update_one(
            {'_id': ObjectId(user_id)},
            {'$set': {'password': hashed_new_password}}
        )
        
        if result.modified_count > 0:
            return jsonify({'success': True, 'message': 'Password changed successfully'}), 200
        else:
            return jsonify({'success': False, 'message': 'Failed to update password. Please try again.'}), 500
            
    except Exception as e:

        return jsonify({'success': False, 'message': 'An error occurred. Please try again.'}), 500

@app.route('/api/cloudinary/property-images/<property_id>')
def list_property_images(property_id):
    try:
        # List all images in the folder for this property
        folder = f'findnearpg/properties/{property_id}/'
        result = cloudinary.api.resources(
            type='upload',
            prefix=folder,
            max_results=100
        )
        image_urls = [item['secure_url'] for item in result.get('resources', [])]
        return jsonify({'status': 'success', 'images': image_urls})
    except Exception as e:
        return jsonify({'status': 'error', 'message': str(e)})

if __name__ == '__main__':
    port = int(os.environ.get('PORT', 5000))
    app.run(host='0.0.0.0', port=port)
