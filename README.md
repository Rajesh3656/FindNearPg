# FindNearPg - PG/Hostel Finder Application

A comprehensive web application for finding and managing PG (Paying Guest) accommodations and hostels.

## 🚀 Quick Start

### Prerequisites

- Python 3.8 or higher
- MongoDB Atlas account and cluster
- Internet connection for MongoDB Atlas and Cloudinary

### Installation

1. **Clone or download the project**
2. **Install dependencies:**

   ```bash
   pip install -r requirements.txt
   ```

3. **Start the application:**

   ```bash
   # Option 1: Using Python launcher (recommended)
   py app.py

   # Option 2: Using batch file
   start.bat

   # Option 3: Using Python 3.11 (alternative)
   start_python311.bat
   ```

4. **Check application status:**
   ```bash
   py check_status.py
   ```

## 🌐 Access Points

Once running, access the application at:

- **Main Website**: http://127.0.0.1:5000
- **Owner Dashboard**: http://127.0.0.1:5000/Owner/login
- **User Signup**: http://127.0.0.1:5000/user/signup
- **Health Check**: http://127.0.0.1:5000/health

## ✨ Features

### For Property Owners

- ✅ Property management with image uploads
- ✅ Dashboard with analytics and notifications
- ✅ Subscription management
- ✅ Review and message management
- ✅ Profile management with OTP verification

### For Users

- ✅ Property search and filtering
- ✅ Contact property owners
- ✅ User registration and login
- ✅ Property reviews and ratings

### Technical Features

- ✅ Loading spinners with percentage indicators
- ✅ Real-time notifications
- ✅ Image compression and optimization
- ✅ Email OTP verification
- ✅ Responsive design
- ✅ Health monitoring

## 🔧 Configuration

### Database

The application connects exclusively to MongoDB Atlas. A stable internet connection is required for the application to function.

### Email Configuration

Email settings are configured in the application for OTP delivery.

### Cloudinary

Image uploads are handled through Cloudinary for optimal performance.

## 🛠️ Troubleshooting

### MongoDB Atlas Connection Issues

If you see SSL handshake errors, please check:

1. Your internet connection
2. MongoDB Atlas cluster status
3. Network firewall settings
4. MongoDB Atlas IP whitelist configuration

The application requires a stable connection to MongoDB Atlas to function.

### Port Already in Use

If port 5000 is busy, modify the port in `app.py`:

```python
app.run(debug=True, host='0.0.0.0', port=5001)  # Change port number
```

### Python Path Issues

Use the batch files provided or ensure Python is in your system PATH.

## 📁 Project Structure

```
FindNearPg/
├── app.py                 # Main Flask application
├── requirements.txt       # Python dependencies
├── start.bat             # Windows startup script
├── check_status.py       # Status checker
├── static/               # Static files (CSS, JS, images)
├── templates/            # HTML templates
│   ├── Owner/           # Owner dashboard templates
│   ├── index.html       # Main page
│   └── ...
└── README.md            # This file
```

## 🔄 Recent Updates

- ✅ Updated all dependencies to latest versions
- ✅ Improved MongoDB connection handling
- ✅ Added comprehensive loading spinners
- ✅ Enhanced error handling and user feedback
- ✅ Added health monitoring endpoints
- ✅ Optimized image upload and compression

## 🆘 Support

If you encounter any issues:

1. Check the console output for error messages
2. Ensure you have a stable internet connection
3. Check MongoDB Atlas cluster status and configuration
4. Verify Cloudinary access for image uploads

## 📝 License

This project is developed for educational and commercial use.
