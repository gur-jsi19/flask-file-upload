# Import necessary modules
from flask import Flask, render_template, request, redirect, url_for, flash, jsonify, send_from_directory
from flask_sqlalchemy import SQLAlchemy
from flask_migrate import Migrate
from werkzeug.utils import secure_filename
from datetime import datetime
import os
from dotenv import load_dotenv

# Load environment variables from .env file
load_dotenv()

# Create Flask application instance
app = Flask(__name__)

# Configure the Flask application
app.config['SECRET_KEY'] = os.getenv('SECRET_KEY')
app.config['UPLOAD_FOLDER'] = os.getenv('UPLOAD_FOLDER', 'uploads')
app.config['MAX_CONTENT_LENGTH'] = int(os.getenv('MAX_CONTENT_LENGTH', 16 * 1024 * 1024))
app.config['SQLALCHEMY_DATABASE_URI'] = os.getenv('DATABASE_URL', 'sqlite:///file_upload.db')
app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False

# Initialize database and migration
db = SQLAlchemy(app)
migrate = Migrate(app, db)

# Ensure upload directory exists
os.makedirs(app.config['UPLOAD_FOLDER'], exist_ok=True)

# Define allowed file extensions
ALLOWED_EXTENSIONS = {'txt', 'pdf', 'png', 'jpg', 'jpeg', 'gif', 'doc', 'docx'}

# Database Model for uploaded files
class UploadedFile(db.Model):
    """
    Database model to store metadata about uploaded files
    
    This table stores information about each uploaded file including:
    - File details (name, size, type)
    - Upload timestamp
    - File location on server
    """
    
    # Primary key - unique identifier for each file
    id = db.Column(db.Integer, primary_key=True)
    
    # Original filename as uploaded by user
    original_filename = db.Column(db.String(255), nullable=False)
    
    # Secure filename stored on server (after sanitization)
    stored_filename = db.Column(db.String(255), nullable=False)
    
    # File size in bytes
    file_size = db.Column(db.Integer, nullable=False)
    
    # MIME type of the file (e.g., 'image/jpeg', 'text/plain')
    file_type = db.Column(db.String(100), nullable=True)
    
    # When the file was uploaded
    upload_date = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    
    # Full path where file is stored
    file_path = db.Column(db.String(500), nullable=False)
    
    def __repr__(self):
        """String representation of UploadedFile object"""
        return f'<UploadedFile {self.original_filename}>'
    
    def get_file_size_formatted(self):
        """
        Format file size in human-readable format
        
        Returns:
            str: Formatted file size (e.g., '1.5 MB', '250 KB')
        """
        size = self.file_size
        for unit in ['B', 'KB', 'MB', 'GB']:
            if size < 1024.0:
                return f"{size:.1f} {unit}"
            size /= 1024.0
        return f"{size:.1f} TB"

def allowed_file(filename):
    """
    Check if the uploaded file has an allowed extension
    
    Args:
        filename (str): Name of the file
    
    Returns:
        bool: True if file extension is allowed, False otherwise
    """
    return '.' in filename and \
           filename.rsplit('.', 1)[1].lower() in ALLOWED_EXTENSIONS

@app.route('/')
def index():
    """
    Home page route - displays recent uploads and main interface
    
    Returns:
        Rendered HTML template with recent files
    """
    # Get 5 most recent uploads to display on home page
    recent_files = UploadedFile.query.order_by(UploadedFile.upload_date.desc()).limit(5).all()
    return render_template('index.html', recent_files=recent_files)

@app.route('/upload', methods=['GET', 'POST'])
def upload_file():
    """
    Handle file upload requests with database tracking
    
    GET: Display upload form
    POST: Process uploaded files and save metadata to database
    
    Returns:
        GET: Rendered upload template
        POST: Redirect to success page or error message
    """
    if request.method == 'POST':
        # Check if file was included in the request
        if 'file' not in request.files:
            flash('No file selected', 'error')
            return redirect(request.url)
        
        file = request.files['file']
        
        # Check if filename is empty
        if file.filename == '':
            flash('No file selected', 'error')
            return redirect(request.url)
        
        # Check if file exists and is allowed
        if file and allowed_file(file.filename):
            # Store original filename
            original_filename = file.filename
            
            # Secure the filename to prevent directory traversal attacks
            secure_name = secure_filename(file.filename)
            
            # Handle duplicate filenames by adding timestamp
            base_name, extension = os.path.splitext(secure_name)
            counter = 1
            while os.path.exists(os.path.join(app.config['UPLOAD_FOLDER'], secure_name)):
                secure_name = f"{base_name}_{counter}{extension}"
                counter += 1
            
            # Save the file to upload directory
            file_path = os.path.join(app.config['UPLOAD_FOLDER'], secure_name)
            file.save(file_path)
            
            # Get file size
            file_size = os.path.getsize(file_path)
            
            # Create database record
            new_file = UploadedFile(
                original_filename=original_filename,
                stored_filename=secure_name,
                file_size=file_size,
                file_type=file.content_type,
                file_path=file_path
            )
            
            # Save to database
            try:
                db.session.add(new_file)
                db.session.commit()
                flash(f'File "{original_filename}" uploaded successfully!', 'success')
            except Exception as e:
                db.session.rollback()
                flash('Database error occurred during upload', 'error')
                # Clean up the file if database save failed
                if os.path.exists(file_path):
                    os.remove(file_path)
            
            return redirect(url_for('index'))
        else:
            flash('File type not allowed. Please check supported formats.', 'error')
            return redirect(request.url)
    
    # If GET request, show upload form
    return render_template('upload.html')

@app.route('/files')
def view_files():
    """
    Display all uploaded files in a management interface
    
    Returns:
        Rendered template with file list and management options
    """
    # Get all files ordered by upload date (newest first)
    all_files = UploadedFile.query.order_by(UploadedFile.upload_date.desc()).all()
    return render_template('files.html', files=all_files)

@app.route('/download/<int:file_id>')
def download_file(file_id):
    """
    Download a specific file by its database ID
    
    Args:
        file_id (int): Database ID of the file to download
    
    Returns:
        File download response or error message
    """
    # Find file in database
    file_record = UploadedFile.query.get_or_404(file_id)
    
    # Check if file still exists on disk
    if not os.path.exists(file_record.file_path):
        flash('File not found on server', 'error')
        return redirect(url_for('view_files'))
    
    # Send file for download
    return send_from_directory(
        app.config['UPLOAD_FOLDER'], 
        file_record.stored_filename,
        as_attachment=True,
        download_name=file_record.original_filename
    )

@app.route('/delete/<int:file_id>', methods=['POST'])
def delete_file(file_id):
    """
    Delete a file from both database and filesystem
    
    Args:
        file_id (int): Database ID of the file to delete
    
    Returns:
        Redirect to files page with success/error message
    """
    # Find file in database
    file_record = UploadedFile.query.get_or_404(file_id)
    
    try:
        # Delete file from filesystem
        if os.path.exists(file_record.file_path):
            os.remove(file_record.file_path)
        
        # Delete record from database
        db.session.delete(file_record)
        db.session.commit()
        
        flash(f'File "{file_record.original_filename}" deleted successfully!', 'success')
    except Exception as e:
        db.session.rollback()
        flash('Error deleting file', 'error')
    
    return redirect(url_for('view_files'))

# Create database tables
with app.app_context():
    db.create_all()

if __name__ == '__main__':
    # Run the Flask application in debug mode
    app.run(debug=True, host='0.0.0.0', port=8000)