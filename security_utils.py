import re
import hashlib
import secrets
from typing import Tuple, Optional
from flask import current_app

class SecurityUtils:
    """Security utility functions for FindNearPg application"""
    
    @staticmethod
    def validate_password(password: str) -> Tuple[bool, str]:
        """
        Validate password strength according to configured policy
        
        Returns:
            Tuple[bool, str]: (is_valid, error_message)
        """
        if not password:
            return False, "Password cannot be empty"
        
        config = current_app.config
        
        # Check minimum length
        min_length = config.get('MIN_PASSWORD_LENGTH', 8)
        if len(password) < min_length:
            return False, f"Password must be at least {min_length} characters long"
        
        # Check for required character types
        if config.get('PASSWORD_REQUIRE_UPPERCASE', True):
            if not re.search(r'[A-Z]', password):
                return False, "Password must contain at least one uppercase letter"
        
        if config.get('PASSWORD_REQUIRE_LOWERCASE', True):
            if not re.search(r'[a-z]', password):
                return False, "Password must contain at least one lowercase letter"
        
        if config.get('PASSWORD_REQUIRE_DIGITS', True):
            if not re.search(r'\d', password):
                return False, "Password must contain at least one digit"
        
        if config.get('PASSWORD_REQUIRE_SPECIAL', True):
            if not re.search(r'[!@#$%^&*(),.?":{}|<>]', password):
                return False, "Password must contain at least one special character"
        
        return True, "Password is valid"
    
    @staticmethod
    def sanitize_input(text: str, max_length: int = 1000) -> str:
        """
        Sanitize user input to prevent XSS and injection attacks
        
        Args:
            text: Input text to sanitize
            max_length: Maximum allowed length
            
        Returns:
            Sanitized text
        """
        if not text:
            return ""
        
        # Truncate if too long
        if len(text) > max_length:
            text = text[:max_length]
        
        # Remove potentially dangerous characters
        dangerous_chars = ['<', '>', '"', "'", '&', ';', '{', '}', '(', ')', 'script', 'javascript']
        sanitized = text
        
        for char in dangerous_chars:
            sanitized = sanitized.replace(char, '')
        
        # Remove HTML tags
        sanitized = re.sub(r'<[^>]+>', '', sanitized)
        
        # Remove multiple spaces
        sanitized = re.sub(r'\s+', ' ', sanitized)
        
        return sanitized.strip()
    
    @staticmethod
    def validate_email(email: str) -> Tuple[bool, str]:
        """
        Validate email format
        
        Returns:
            Tuple[bool, str]: (is_valid, error_message)
        """
        if not email:
            return False, "Email cannot be empty"
        
        # Basic email regex pattern
        pattern = r'^[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}$'
        
        if not re.match(pattern, email):
            return False, "Invalid email format"
        
        # Check length
        if len(email) > 254:  # RFC 5321 limit
            return False, "Email address too long"
        
        return True, "Email is valid"
    
    @staticmethod
    def validate_phone(phone: str) -> Tuple[bool, str]:
        """
        Validate phone number format (Indian format)
        
        Returns:
            Tuple[bool, str]: (is_valid, error_message)
        """
        if not phone:
            return False, "Phone number cannot be empty"
        
        # Remove all non-digit characters
        digits_only = re.sub(r'\D', '', phone)
        
        # Check if it's a valid Indian mobile number
        if len(digits_only) == 10 and digits_only.startswith(('6', '7', '8', '9')):
            return True, "Phone number is valid"
        elif len(digits_only) == 12 and digits_only.startswith('91'):
            # Remove country code and check
            mobile_part = digits_only[2:]
            if mobile_part.startswith(('6', '7', '8', '9')):
                return True, "Phone number is valid"
        
        return False, "Invalid phone number format (should be 10 digits starting with 6,7,8,9)"
    
    @staticmethod
    def generate_secure_token(length: int = 32) -> str:
        """
        Generate a cryptographically secure random token
        
        Args:
            length: Length of the token
            
        Returns:
            Secure random token
        """
        return secrets.token_urlsafe(length)
    
    @staticmethod
    def hash_data(data: str) -> str:
        """
        Create a SHA-256 hash of data
        
        Args:
            data: Data to hash
            
        Returns:
            SHA-256 hash
        """
        return hashlib.sha256(data.encode()).hexdigest()
    
    @staticmethod
    def validate_file_extension(filename: str, allowed_extensions: set = None) -> Tuple[bool, str]:
        """
        Validate file extension
        
        Args:
            filename: Name of the file
            allowed_extensions: Set of allowed extensions (defaults to config)
            
        Returns:
            Tuple[bool, str]: (is_valid, error_message)
        """
        if not filename:
            return False, "No filename provided"
        
        if allowed_extensions is None:
            allowed_extensions = current_app.config.get('ALLOWED_EXTENSIONS', {'png', 'jpg', 'jpeg', 'gif', 'webp'})
        
        # Get file extension
        if '.' not in filename:
            return False, "No file extension found"
        
        extension = filename.rsplit('.', 1)[1].lower()
        
        if extension not in allowed_extensions:
            return False, f"File type not allowed. Allowed types: {', '.join(allowed_extensions)}"
        
        return True, "File extension is valid"
    
    @staticmethod
    def validate_file_size(file_size: int, max_size: int = None) -> Tuple[bool, str]:
        """
        Validate file size
        
        Args:
            file_size: Size of the file in bytes
            max_size: Maximum allowed size in bytes (defaults to config)
            
        Returns:
            Tuple[bool, str]: (is_valid, error_message)
        """
        if max_size is None:
            max_size = current_app.config.get('MAX_CONTENT_LENGTH', 16 * 1024 * 1024)  # 16MB default
        
        if file_size > max_size:
            max_size_mb = max_size / (1024 * 1024)
            return False, f"File too large. Maximum size: {max_size_mb:.1f}MB"
        
        return True, "File size is valid"
    
    @staticmethod
    def sanitize_filename(filename: str) -> str:
        """
        Sanitize filename to prevent path traversal and other security issues
        
        Args:
            filename: Original filename
            
        Returns:
            Sanitized filename
        """
        if not filename:
            return ""
        
        # Remove path separators and dangerous characters
        dangerous_chars = ['/', '\\', ':', '*', '?', '"', '<', '>', '|']
        sanitized = filename
        
        for char in dangerous_chars:
            sanitized = sanitized.replace(char, '_')
        
        # Remove multiple underscores
        sanitized = re.sub(r'_+', '_', sanitized)
        
        # Limit length
        if len(sanitized) > 255:
            name, ext = sanitized.rsplit('.', 1) if '.' in sanitized else (sanitized, '')
            max_name_length = 255 - len(ext) - 1 if ext else 255
            sanitized = name[:max_name_length] + ('.' + ext if ext else '')
        
        return sanitized.strip('_.')
    
    @staticmethod
    def validate_price(price: str) -> Tuple[bool, str]:
        """
        Validate price input
        
        Args:
            price: Price string to validate
            
        Returns:
            Tuple[bool, str]: (is_valid, error_message)
        """
        if not price:
            return False, "Price cannot be empty"
        
        try:
            price_float = float(price)
            if price_float < 0:
                return False, "Price cannot be negative"
            if price_float > 1000000:  # 1 million limit
                return False, "Price too high"
            return True, "Price is valid"
        except ValueError:
            return False, "Invalid price format"
    
    @staticmethod
    def validate_rating(rating: str) -> Tuple[bool, str]:
        """
        Validate rating input (1-5 stars)
        
        Args:
            rating: Rating string to validate
            
        Returns:
            Tuple[bool, str]: (is_valid, error_message)
        """
        if not rating:
            return False, "Rating cannot be empty"
        
        try:
            rating_float = float(rating)
            if rating_float < 1 or rating_float > 5:
                return False, "Rating must be between 1 and 5"
            return True, "Rating is valid"
        except ValueError:
            return False, "Invalid rating format" 