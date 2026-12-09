"""Text library for the Skill Exchange Platform data generator.

Everything a person would read (skills, bios, listing descriptions, chat messages,
reviews, report details) comes from here, so it can be edited without touching
the generator logic.

Placeholders used in message templates:
  {you}         first name of the person receiving the message
  {me}          first name of the sender
  {my_skill}    a skill the sender teaches in this conversation
  {their_skill} a skill the sender wants to learn from the other person
  {rq_skill}    requester's offered skill in an exchange request
  {rc_skill}    recipient's offered skill in an exchange request
  {day} {time} {place} {years}
A template is only used when every placeholder it needs has a value.
"""

# ---------------------------------------------------------------- skills
# (name, category, popularity boost). The first 15 are the small (demo) catalog.
SKILLS = [
    ('Guitar', 'Music', 3.0), ('English', 'Languages', 3.5), ('Python', 'Programming', 3.5),
    ('Piano', 'Music', 2.5), ('German', 'Languages', 2.0), ('Spanish', 'Languages', 2.0),
    ('JavaScript', 'Programming', 2.5), ('Machine Learning', 'Data & AI', 2.5), ('Excel', 'Data & AI', 2.0),
    ('Graphic Design', 'Design', 2.0), ('Photography', 'Photography & Video', 2.0), ('Baking', 'Cooking & Food', 1.8),
    ('Yoga', 'Sports & Fitness', 1.8), ('Chess', 'Games & Hobbies', 1.6), ('Public Speaking', 'Business & Career', 1.6),
    # Music
    ('Violin', 'Music', 1.0), ('Drums', 'Music', 1.2), ('Singing', 'Music', 1.5), ('Bass Guitar', 'Music', 0.8),
    ('Ukulele', 'Music', 0.9), ('Saxophone', 'Music', 0.7), ('Music Theory', 'Music', 1.0), ('Music Production', 'Music', 1.3),
    ('DJing', 'Music', 0.8), ('Songwriting', 'Music', 0.9), ('Flute', 'Music', 0.6), ('Cello', 'Music', 0.6),
    ('Bağlama', 'Music', 0.9), ('Oud', 'Music', 0.6), ('Harmonica', 'Music', 0.4), ('Accordion', 'Music', 0.4),
    # Languages
    ('Turkish', 'Languages', 2.2), ('French', 'Languages', 1.6), ('Italian', 'Languages', 1.1), ('Arabic', 'Languages', 1.0),
    ('Russian', 'Languages', 1.1), ('Japanese', 'Languages', 1.3), ('Korean', 'Languages', 1.3), ('Mandarin Chinese', 'Languages', 1.0),
    ('Azerbaijani', 'Languages', 0.8), ('Portuguese', 'Languages', 0.8), ('Dutch', 'Languages', 0.6), ('Persian', 'Languages', 0.6),
    ('Sign Language', 'Languages', 0.5), ('Greek', 'Languages', 0.5), ('Hindi', 'Languages', 0.5), ('Polish', 'Languages', 0.4),
    ('Swedish', 'Languages', 0.4),
    # Programming
    ('Java', 'Programming', 1.6), ('C++', 'Programming', 1.5), ('C#', 'Programming', 1.1), ('Go', 'Programming', 0.8),
    ('Rust', 'Programming', 0.7), ('SQL', 'Programming', 1.8), ('HTML & CSS', 'Programming', 1.6), ('React', 'Programming', 1.5),
    ('Node.js', 'Programming', 1.1), ('Flask', 'Programming', 0.8), ('Django', 'Programming', 0.9), ('Swift', 'Programming', 0.6),
    ('Kotlin', 'Programming', 0.6), ('Git & GitHub', 'Programming', 1.2), ('Linux Command Line', 'Programming', 0.9),
    ('TypeScript', 'Programming', 1.0), ('PHP', 'Programming', 0.6), ('Docker', 'Programming', 0.9), ('Bash Scripting', 'Programming', 0.6),
    # Data & AI
    ('Deep Learning', 'Data & AI', 1.6), ('Data Analysis', 'Data & AI', 1.8), ('Statistics', 'Data & AI', 1.3),
    ('Data Visualization', 'Data & AI', 1.0), ('Power BI', 'Data & AI', 0.8), ('Tableau', 'Data & AI', 0.6),
    ('Natural Language Processing', 'Data & AI', 0.9), ('Computer Vision', 'Data & AI', 0.8), ('Pandas', 'Data & AI', 1.0),
    ('R Programming', 'Data & AI', 0.6), ('Prompt Engineering', 'Data & AI', 0.9), ('Big Data with Spark', 'Data & AI', 0.5),
    ('Time Series Forecasting', 'Data & AI', 0.5),
    # Design
    ('UI/UX Design', 'Design', 1.5), ('Figma', 'Design', 1.2), ('Adobe Photoshop', 'Design', 1.2), ('Adobe Illustrator', 'Design', 0.9),
    ('Logo Design', 'Design', 0.8), ('3D Modeling with Blender', 'Design', 0.9), ('Interior Design', 'Design', 0.7),
    ('Typography', 'Design', 0.5), ('Animation', 'Design', 0.8), ('Procreate Illustration', 'Design', 0.7), ('Web Design', 'Design', 1.0),
    ('Fashion Design', 'Design', 0.6),
    # Photography & Video
    ('Photo Editing with Lightroom', 'Photography & Video', 1.0), ('Video Editing', 'Photography & Video', 1.5),
    ('Filmmaking', 'Photography & Video', 0.8), ('Drone Photography', 'Photography & Video', 0.4),
    ('Smartphone Photography', 'Photography & Video', 0.8), ('Podcast Production', 'Photography & Video', 0.6),
    ('YouTube Content Creation', 'Photography & Video', 0.9), ('Portrait Photography', 'Photography & Video', 0.7),
    ('Stop Motion Animation', 'Photography & Video', 0.3),
    # Cooking & Food
    ('Turkish Cuisine', 'Cooking & Food', 1.3), ('Pastry', 'Cooking & Food', 0.9), ('Italian Cooking', 'Cooking & Food', 1.0),
    ('Vegan Cooking', 'Cooking & Food', 0.8), ('Sushi Making', 'Cooking & Food', 0.6), ('Coffee Brewing', 'Cooking & Food', 0.9),
    ('Bread Making', 'Cooking & Food', 0.7), ('Meal Prep', 'Cooking & Food', 0.8), ('Cake Decorating', 'Cooking & Food', 0.6),
    ('Azerbaijani Cuisine', 'Cooking & Food', 0.5), ('Fermentation', 'Cooking & Food', 0.3), ('Mixology', 'Cooking & Food', 0.5),
    ('Cheese Making', 'Cooking & Food', 0.3), ('Chocolate Making', 'Cooking & Food', 0.4),
    # Sports & Fitness
    ('Pilates', 'Sports & Fitness', 1.0), ('Running', 'Sports & Fitness', 1.1), ('Swimming', 'Sports & Fitness', 1.1),
    ('Tennis', 'Sports & Fitness', 1.0), ('Football', 'Sports & Fitness', 1.2), ('Basketball', 'Sports & Fitness', 1.0),
    ('Boxing', 'Sports & Fitness', 0.8), ('Rock Climbing', 'Sports & Fitness', 0.7), ('Cycling', 'Sports & Fitness', 0.7),
    ('Weight Training', 'Sports & Fitness', 1.2), ('Calisthenics', 'Sports & Fitness', 0.8), ('Table Tennis', 'Sports & Fitness', 0.6),
    ('Volleyball', 'Sports & Fitness', 0.7), ('Skateboarding', 'Sports & Fitness', 0.5), ('Karate', 'Sports & Fitness', 0.5),
    ('Horse Riding', 'Sports & Fitness', 0.3), ('Skiing', 'Sports & Fitness', 0.5), ('Surfing', 'Sports & Fitness', 0.4),
    # Arts & Crafts
    ('Drawing', 'Arts & Crafts', 1.4), ('Watercolor Painting', 'Arts & Crafts', 0.9), ('Oil Painting', 'Arts & Crafts', 0.6),
    ('Calligraphy', 'Arts & Crafts', 0.8), ('Knitting', 'Arts & Crafts', 0.7), ('Crochet', 'Arts & Crafts', 0.7),
    ('Pottery', 'Arts & Crafts', 0.8), ('Origami', 'Arts & Crafts', 0.4), ('Sewing', 'Arts & Crafts', 0.6),
    ('Jewelry Making', 'Arts & Crafts', 0.4), ('Embroidery', 'Arts & Crafts', 0.4), ('Ebru Marbling Art', 'Arts & Crafts', 0.4),
    ('Woodworking', 'Arts & Crafts', 0.4), ('Sculpture', 'Arts & Crafts', 0.3), ('Street Art', 'Arts & Crafts', 0.3),
    # Dance
    ('Salsa', 'Dance', 0.8), ('Tango', 'Dance', 0.6), ('Hip Hop Dance', 'Dance', 0.7), ('Ballet', 'Dance', 0.5),
    ('Contemporary Dance', 'Dance', 0.5), ('Bachata', 'Dance', 0.6), ('Folk Dance', 'Dance', 0.4), ('Breakdance', 'Dance', 0.3),
    # Academic
    ('Calculus', 'Academic', 1.2), ('Linear Algebra', 'Academic', 1.1), ('Physics', 'Academic', 1.0), ('Chemistry', 'Academic', 0.8),
    ('Biology', 'Academic', 0.7), ('Economics', 'Academic', 0.8), ('Essay Writing', 'Academic', 0.9), ('Academic Writing', 'Academic', 1.0),
    ('History', 'Academic', 0.5), ('Philosophy', 'Academic', 0.6), ('Probability', 'Academic', 0.8), ('Discrete Mathematics', 'Academic', 0.7),
    ('Exam Preparation', 'Academic', 0.9), ('Organic Chemistry', 'Academic', 0.4), ('Geography', 'Academic', 0.3),
    # Business & Career
    ('Digital Marketing', 'Business & Career', 1.1), ('SEO', 'Business & Career', 0.6), ('Social Media Marketing', 'Business & Career', 0.9),
    ('Personal Finance', 'Business & Career', 0.9), ('Investing Basics', 'Business & Career', 0.8), ('Accounting', 'Business & Career', 0.5),
    ('Project Management', 'Business & Career', 0.8), ('CV Writing', 'Business & Career', 0.9), ('Interview Preparation', 'Business & Career', 1.0),
    ('Entrepreneurship', 'Business & Career', 0.6), ('Negotiation', 'Business & Career', 0.5), ('Copywriting', 'Business & Career', 0.5),
    ('E-commerce', 'Business & Career', 0.5), ('Sales', 'Business & Career', 0.4),
    # Games & Hobbies
    ("Rubik's Cube", 'Games & Hobbies', 0.6), ('Magic Tricks', 'Games & Hobbies', 0.4), ('Board Game Design', 'Games & Hobbies', 0.3),
    ('Gardening', 'Games & Hobbies', 0.6), ('Bird Watching', 'Games & Hobbies', 0.2), ('Fishing', 'Games & Hobbies', 0.3),
    ('Astronomy', 'Games & Hobbies', 0.5), ('Game Development', 'Games & Hobbies', 0.9), ('Juggling', 'Games & Hobbies', 0.2),
    ('Lego Building', 'Games & Hobbies', 0.2), ('Backgammon', 'Games & Hobbies', 0.5), ('Go Board Game', 'Games & Hobbies', 0.2),
    # Life Skills & Wellness
    ('Meditation', 'Life Skills & Wellness', 1.0), ('Mindfulness', 'Life Skills & Wellness', 0.7), ('First Aid', 'Life Skills & Wellness', 0.6),
    ('Car Maintenance', 'Life Skills & Wellness', 0.4), ('Home Repair', 'Life Skills & Wellness', 0.4), ('Time Management', 'Life Skills & Wellness', 0.9),
    ('Nutrition Basics', 'Life Skills & Wellness', 0.7), ('Makeup Artistry', 'Life Skills & Wellness', 0.6), ('Hairdressing', 'Life Skills & Wellness', 0.3),
    ('Barbering', 'Life Skills & Wellness', 0.3), ('Pet Training', 'Life Skills & Wellness', 0.4), ('Self Defense', 'Life Skills & Wellness', 0.5),
    ('Home Organization', 'Life Skills & Wellness', 0.3),
]

SKILL_DESCRIPTIONS = {
    'Music': ['Playing and practising {s}, from first steps to full songs.', 'Technique, rhythm and repertoire for {s}.'],
    'Languages': ['Speaking, listening, reading and writing in {s}.', 'Everyday conversation and grammar in {s}.'],
    'Programming': ['Writing, reading and debugging code with {s}.', 'Building real projects with {s}.'],
    'Data & AI': ['Working with data and models using {s}.', 'Concepts and hands-on practice in {s}.'],
    'Design': ['Visual and creative work with {s}.', 'Principles and tools of {s}.'],
    'Photography & Video': ['Shooting, editing and storytelling with {s}.', 'Practical skills for {s}.'],
    'Cooking & Food': ['Recipes and techniques for {s}.', 'Hands-on kitchen practice in {s}.'],
    'Sports & Fitness': ['Training, technique and safety in {s}.', 'Getting started and improving at {s}.'],
    'Arts & Crafts': ['Materials, techniques and projects in {s}.', 'Creative practice in {s}.'],
    'Dance': ['Steps, rhythm and partner work in {s}.', 'Learning {s} from the basics.'],
    'Academic': ['Understanding and practising {s}.', 'Tutoring and problem solving in {s}.'],
    'Business & Career': ['Practical, career focused skills in {s}.', 'Real world practice in {s}.'],
    'Games & Hobbies': ['Learning and enjoying {s}.', 'Tips, practice and fun with {s}.'],
    'Life Skills & Wellness': ['Everyday skills and habits around {s}.', 'Practical guidance on {s}.'],
}

# ---------------------------------------------------------------- people
OCCUPATIONS = [
    'Computer engineering student', 'Third year economics student', 'Software developer', 'High school teacher',
    'Graphic designer', 'Nurse', 'Musician', 'Data analyst', 'Architecture student', 'Freelance translator',
    'Product manager', 'Retired engineer', 'Chef', 'Photographer', 'Medical student', 'PhD student in physics',
    'Marketing specialist', 'Barista and part time musician', 'Mechanical engineering student', 'Civil engineer',
    'Primary school teacher', 'Industrial design student', 'Accountant', 'Startup founder', 'Psychology student',
    'Mathematics student', 'Yoga instructor', 'Lawyer', 'UX researcher', 'Video editor', 'Pharmacist',
    'Electrical engineering student', 'Content creator', 'Customer support specialist', 'Masters student in data science',
]
CITIES = ['Istanbul', 'Istanbul', 'Istanbul', 'Istanbul', 'Ankara', 'Izmir', 'Bursa', 'Antalya', 'Eskişehir', 'Baku',
          'Baku', 'Berlin', 'London', 'Amsterdam', 'Madrid', 'Paris', 'Milan', 'Warsaw', 'Jakarta', 'Toronto']
BIOS = [
    '{occ} based in {city}. I can help with {offers} and I would love to learn {learns}.',
    '{occ} from {city}. Teaching {offers} is fun for me. Currently trying to get better at {learns}.',
    'Hi! {occ} in {city}. Happy to share what I know about {offers}. Looking for someone patient to teach me {learns}.',
    'Living in {city}, working as a {occ_l}. Ask me about {offers}!',
    '{occ}. In my free time I teach {offers}. On my list to learn: {learns}.',
    'I believe everyone has something to teach. Mine is {offers}. I am here to learn {learns}.',
    '{occ} who loves {offers}. {city} based, open to online sessions too.',
    'Curious person, {occ_l}, {city}. Swapping {offers} for {learns} sounds like a great deal to me.',
    'Weekend learner, weekday {occ_l}. I can teach {offers}.',
    'New in {city}. I would like to meet people, learn {learns} and help with {offers}.',
]
BIOS_LEARN_ONLY = [
    '{occ} in {city}. Mostly here to learn {learns}, but happy to help where I can.',
    'Beginner at {learns} and excited to start. {occ}, {city}.',
]

LISTING_OFFER = [
    'I have been doing {s} for {years} years and enjoy teaching beginners.',
    'Can teach the basics of {s} and help you build good habits.',
    '{years} years of experience. Patient and structured lessons.',
    'I taught {s} to friends and classmates, happy to share what I know.',
    'Comfortable with intermediate topics in {s}. Online or in person.',
    'I use {s} every day at work, so I can show practical tips.',
    'Relaxed sessions, we go at your pace.',
    'Lessons focused on real examples rather than theory.',
]
LISTING_LEARN = [
    'Complete beginner, want to learn {s} properly.',
    'I know a little {s} but want to improve.',
    'Looking for someone patient to help me get started with {s}.',
    'I tried learning {s} alone, now I want a real teacher.',
    'Need {s} for my studies, would love some help.',
    'Always wanted to learn {s}. Weekends work best for me.',
]

# ---------------------------------------------------------------- conversation parts
DAYS = ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday', 'this weekend', 'tomorrow',
        'next Tuesday', 'next Saturday', 'Sunday morning']
TIMES = ['10:00', '11:30', '13:00', '14:00', '15:30', '17:00', '18:30', '19:00', '20:00', 'after 6 pm', 'in the morning',
         'around noon']
PLACES = ['online on Zoom', 'on Google Meet', 'at the campus library', 'at a café in Kadıköy', 'at a café in Beşiktaş',
          'on Discord', 'online', 'at the park', 'at the community centre', 'at a coworking space in Şişli']
EMOJI = ['', '', '', '', '', ' 🙂', ' 😊', ' 👍', ' 🙏']

# Paired pools: (prompt, [replies]). The reply is written by the other person, with their own context.
GREET_QA = [
    ('Hi {you}! I saw you offer {their_skill}. I would love to learn it.',
     ['Hi {you}! Sure, I would be happy to help.', 'Hey! Nice to meet you. What is your level right now?',
      'Hi! Thanks for reaching out, I would love to teach it.']),
    ('Hello {you}, your {their_skill} listing caught my eye. Are you still teaching?',
     ['Hello! Yes, I am still teaching.', 'Hi {you}, yes I am! Happy to help.', 'Yes, still teaching. Nice to meet you!']),
    ('Hey {you}! I am looking for someone to teach me {their_skill}. Interested in a swap?',
     ['Hey! Sure, a swap sounds great.', 'Hi {you}, yes, I am interested!', 'Definitely, what can you offer?']),
    ('Hi! I am {me}. I have wanted to learn {their_skill} for ages, could you help me?',
     ['Hi {you}, nice to meet you! Of course.', 'Hey {you}! Sure, I would be happy to help.']),
    ('Hi {you}, I came across your profile. Do you have time for {their_skill} sessions?',
     ['Hi! Yes, I have some free time these weeks.', 'Hello {you}, yes I do. Let us figure something out.']),
    ('Hello! Are you open to an exchange? I want to learn {their_skill}.',
     ['Hello! Yes, I am open to it.', 'Hi! Sure, sounds good.']),
    ('Hey, I saw your {their_skill} listing. I am a total beginner, is that okay?',
     ['Of course, beginners are totally fine!', 'Hi {you}, no problem at all. Everyone starts somewhere 🙂']),
    ('Hi {you}, quick question about your {their_skill} lessons. Do you teach online too?',
     ['Hi! Yes, I teach online and in person.', 'Yes, online is totally fine for me.']),
    ('Merhaba {you}! I am interested in learning {their_skill} from you.',
     ['Merhaba {you}! Happy to hear that.', 'Merhaba! Sure, let us talk.']),
    ('Hi {you}! Your profile says you teach {their_skill}. That is exactly what I am looking for.',
     ['Hi {you}! Great, I would be happy to help.', 'Hey, glad you found me! Let us do it.']),
]
OFFER_BACK = [
    'In return I can teach you {my_skill}, if you are interested.',
    'I could teach you {my_skill} in exchange. I saw it on your learning list!',
    'Would {my_skill} work for you in return? I have been doing it for {years} years.',
    'I can offer {my_skill} lessons back.',
    'If you like, we can swap: you teach me {their_skill}, I teach you {my_skill}.',
]
OFFER_BACK_REPLY = [
    '{their_skill} would be perfect, I wanted to learn that anyway!',
    'Oh nice, I have been wanting to learn {their_skill}. Deal!',
    'That sounds like a fair swap to me.',
    'Perfect, let us do it.',
    'Great, I am in!',
]
EXPERIENCE_QA = [
    ('How long have you been doing {their_skill}?',
     ['About {years} years now, mostly self taught.', 'Since high school, so quite a while.',
      'Around {years} years, I took lessons as a kid.']),
    ('Have you taught {their_skill} before?',
     ['Yes, I helped a few friends before and it went well.', 'Not officially, but I tutored some classmates.',
      'This would be my first time teaching, but I know it well.']),
    ('What level are you at with {my_skill}?',
     ['I am still a beginner, I only know the basics.', 'Complete beginner honestly 😅',
      'I took a course last year but forgot most of it 😅', 'Intermediate I would say, I want to improve.']),
    ('Do you have any materials for {their_skill} or should I prepare something?',
     ['I have some notes and exercises I can share.', 'I will bring everything, no need to prepare.',
      'Maybe just a notebook, I have the rest.']),
    ('What would you like to get out of the lessons?',
     ['I want to be able to use it confidently by the summer.', 'Mostly the basics, so I can continue on my own.',
      'I need it for an internship application.', 'Just to have fun and learn something new.']),
    ('Are you learning {my_skill} for school or just for fun?',
     ['Mostly for fun, but it would help with my studies too.', 'For my job actually.', 'Just for fun!',
      'For school, I have a course next semester.']),
]
FORMAT_QA = [
    ('Would online work for you, or do you prefer meeting in person?',
     ['Online is easier for me.', 'In person would be nicer, if you are close by.', 'Either is fine with me!']),
    ('Weekends are best for me. How about you?',
     ['Weekends work for me too.', 'I prefer weekday evenings, but I can do Sundays.']),
    ('How about {day} at {time}?', ['Works for me!', 'Perfect.', 'Could we do a bit later?']),
    ('Can we do {day} {place}?', ['Sounds good!', 'Sure, see you there.']),
    ('I am free most evenings after 6. Does that work?',
     ['Yes, evenings are good for me too.', 'Most evenings are fine, except Fridays.']),
    ('One hour per session sounds good?', ['One hour is perfect.', 'Maybe 90 minutes? One hour goes fast.']),
    ('Maybe every two weeks? I am a bit busy with exams.', ['Sure, totally understandable.', 'Okay, every two weeks then.']),
    ('Should we alternate, one week your lesson, the next week mine?',
     ['Good idea, let us do that.', 'Or we could do both in one meeting?']),
]
SMALLTALK_QA = [
    ('How is your week going?', ['Pretty busy, but good! You?', 'Not bad, a lot of deadlines though.', 'Good, thanks for asking 🙂']),
    ('Are you also a student?', ['Yes, I am in my third year.', 'No, I work full time.', 'Yes, I just started my masters.']),
    ('How was your weekend?', ['Relaxing, I mostly stayed home.', 'Great, I went to the seaside!', 'Too short haha']),
    ('Hope you are doing well!', ['I am, thanks! Hope you are too.', 'All good here, thanks 🙂']),
    ('I have an exam on {day}, wish me luck!', ['Good luck, you will do great!', 'Good luck! Tell me how it goes.']),
]
# only used after a pause of hours or days
LATE_QA = [
    ('Sorry for the late reply, exams are killing me 😅', ['No worries at all, good luck!', 'Totally understand, take your time.']),
    ('Just saw your message, sorry!', ['No problem!', 'No worries 🙂']),
    ('Sorry, I was travelling and could not answer.', ['No problem, hope it was a nice trip!', 'No worries!']),
]
# short acknowledgements, always from the other person, so they work after any statement
ACK = [
    'Nice!', 'Okay 👍', 'Got it 👍', 'Okay great', 'Cool!', 'Ah okay', 'Good to know!', 'Great!', 'Oh nice!',
]
KICKOFF_QA = [
    ('Great! When should we have our first session?',
     ['How about {day} at {time}?', 'I am free {day}, does that work?', 'Maybe {day}? Online or in person is fine.']),
    ('Yay! Should we start this week?', ['Yes, {day} works for me.', 'Next week would be better for me. Is {day} okay?']),
    ('Thanks! Online or in person for the first lesson?', ['Online is easier for me.', 'In person, {place}?']),
    ('Perfect! When are you free for the first lesson?',
     ['{day} after 6 works for me.', 'Weekends are easiest. Saturday morning?', 'I am flexible this week, you choose!']),
    ('Nice! Let us plan the first session. What days suit you?',
     ['Weekday evenings are best for me.', '{day} or {day2}, whichever you prefer.', 'Anything except Mondays.']),
    ('Happy to start! Should we begin with your lesson or mine?',
     ['Yours first, I am curious!', 'Let us start with mine, I already have a plan.', 'We can do both in the same meeting.']),
    ('Awesome. Do you want to meet {place} for the first one?',
     ['Sounds good to me.', 'Online would be easier this week, is that okay?']),
    ('Great, let us set a date. How about {day}?', ['Works for me!', '{day2} would be better, if possible.', 'Perfect, see you then.']),
]
SCHEDULE_QA = [
    ('Are we still on for {day}?', ['Yes, see you then!', 'Yes! Same place as last time?']),
    ('Can we move it to {time}?', ['Sure, works for me.', 'No problem.']),
    ('See you {day} at {time}!', ['See you! 👋', 'See you then!']),
    ('I might be 10 minutes late, sorry!', ['No problem, I will wait.', 'No worries!']),
    ('I sent you the meeting link.', ['Got it, thanks!', 'Thanks, see you there.']),
    ('Does {day} still work for you?', ['Yes, perfect.', 'Actually, can we do the day after?']),
    ('Shall we keep the same time as last week?', ['Yes, that works best.', 'Sure!']),
    ('Can we skip this week? Something came up.', ['Of course, no problem. Next week then?', 'Sure, hope everything is okay!']),
    ('Next session {day}?', ['Yes!', 'Works for me 👍']),
]
LESSON_QA = [
    ('Thanks for today, that was really helpful!', ['Glad it helped! Thanks to you too.', 'Thank you too, see you next time!']),
    ('Can you send me the exercises from today?', ['Sure, sending them tonight.', 'Yes! I will put them in our shared folder.']),
    ('Same time next week?', ['Yes, works for me!', 'Can we do one hour later?', 'Perfect, see you then.']),
    ('I recorded myself practising, can I send it to you?', ['Of course, send it over!', 'Yes please, I will give you feedback.']),
    ('I struggled a bit with the homework, can we go over it again?',
     ['Sure, we can start with that next time.', 'No problem, it is a tricky part.']),
    ('Do you have any resources you recommend for {their_skill}?',
     ['I will send you a few links later.', 'Yes, there is a great YouTube channel, I will share it.']),
    ('You are learning {my_skill} much faster than I expected!',
     ['Haha thanks, you are a good teacher 😊', 'Thank you, I have been practising a lot.']),
    ('Great progress today!', ['Thanks! I am starting to enjoy it.', 'Thank you 😊']),
    ('Here are the notes from our session.', ['Thanks, got them!', 'Perfect, thank you!']),
    ('I found a nice video about {their_skill}, sharing it with you.', ['Oh nice, I will watch it tonight.', 'Thanks, looks useful!']),
    ('I think next time we can try something harder.', ['Yes, I am ready for it!', 'Okay, a bit scary but let us try haha']),
    ('How did the practice go this week?', ['Better than I expected!', 'Honestly I did not have much time 😅',
                                           'Good, but I still mix up some things.']),
]
# lesson statements that need no reply
LESSON = [
    'I practised what you showed me, it is getting easier.', 'Today was fun, thank you!',
    'I finally understood it after your explanation.', 'Thanks for your patience today 🙏',
    'Let me know if anything was unclear in my part.', 'You explain things really clearly.',
]
PROPOSE = [
    'I just sent you an exchange request: my {rq_skill} for your {rc_skill}.',
    'Sent you an exchange request! Take a look when you have time.',
    'I made it official and sent a request for {rc_skill} in exchange for {rq_skill}.',
    'Just created the exchange request in the app.',
    'Request sent! Let me know if anything needs changing.',
    'Okay, request is in! {rq_skill} for {rc_skill}.',
    'I sent the request through the app so it is official 🙂',
    'Just sent it, you should see it in your requests.',
    'Created the exchange: I teach {rq_skill}, you teach {rc_skill}.',
    'Request on its way!',
]
ACCEPT = [
    'Accepted! Looking forward to it.', 'Done, I accepted your request 🎉', 'Accepted, let us start!',
    'I accepted the exchange, excited to start!', 'Just accepted it!',
    'Accepted 🙂', 'Got it and accepted!', 'Yes! Accepted the request.', 'Accepted, this will be fun.',
    'Just saw it and accepted, thanks!',
]
REJECT = [
    'Sorry, I do not have time this month, so I declined the request.',
    'I had to decline for now, my schedule is too full. Maybe later?',
    'I declined it, sorry. I think our levels do not match well.',
    'Sorry, I will not be able to do this one.',
    'Sorry, I declined it. I already have too many exchanges going on.',
    'I had to say no for now, I am moving next month. Sorry!',
    'Declined, sorry. I am not teaching that level right now.',
]
CANCEL = [
    'I cancelled my request for now, something came up.', 'Sorry, I had to cancel the request, I am travelling next month.',
    'Cancelled it, I will send a new one when I have more time.', 'I withdrew the request, sorry about that.',
    'I cancelled it, my exams start soon. Sorry!', 'Cancelled the request, I need to sort out my schedule first.',
]
REJECT_REPLY = [
    'No problem, maybe another time!', 'Totally understand, thanks for letting me know.', 'Oh okay, no worries.',
    'That is fine, good luck with everything!', 'Okay, thanks for being honest.',
]
CANCEL_REPLY = [
    'No problem, let me know when you are free.', 'Okay, no worries!', 'Understood, take care.',
    'Sure, just send a new one whenever you want.',
]
WRAPUP_QA = [
    ('Let us do another exchange sometime!', ['Definitely!', 'Yes, I would love that.']),
    ('Thanks again, good luck with {my_skill}!', ['Thank you, I will keep practising!', 'Thanks, good luck to you too!']),
    ('I will leave you a review 🙂', ['Me too!', 'Thanks, I will do the same.']),
    ('This was really fun.', ['Agreed, I enjoyed it a lot.', 'Yes, it was!']),
    ('Keep practising!', ['I will, thanks!', 'Will do!']),
    ('If you ever want to continue, just message me.', ['Sure, I will!', 'Thanks, I might do that.']),
    ('Thank you, I learned a lot.', ['Me too, thank you!', 'Glad to hear that!']),
    ('Take care!', ['You too!', 'Take care 👋']),
]
PENDING_NUDGE = ['Did you see my request?', 'Just checking if you saw the exchange request 🙂', 'No rush, but did you get my request?']
CONSENT = [
    'I turned on contact sharing for our exchange, you can call me if that is easier.',
    'I shared my contact details with you in the app.', 'Gave consent to share my number, feel free to text me.',
    'Shared my contact info so we can coordinate faster.',
    'I allowed contact sharing, my number is in the app now.', 'Turned on contact sharing so we can text.',
    'Shared my email with you through the app.',
]
REVOKE = [
    'I turned contact sharing off again, let us keep chatting here.', 'I withdrew my contact sharing, hope that is okay.',
]
COMPLETE = [
    'I marked our exchange as completed. Thank you so much!', 'We are done! I marked it as completed 🎉',
    'Marked the exchange as completed, this was great.', 'Completed! Thanks for everything.',
    'Just marked it as completed. Thanks a lot!', 'All done, marked as completed 🙂',
    'I set the exchange to completed. It was a pleasure!', 'Marked it completed, great working with you.',
]
WRAPUP = [
    'Let us do another exchange sometime!', 'Thanks again, good luck with {my_skill}!', 'I will leave you a review 🙂',
    'This was really fun.', 'Keep practising!', 'If you ever want to continue, just message me.',
    'Thank you, I learned a lot.', 'Take care!',
]
GHOST = ['Hi, are you still offering {their_skill}?', 'Just checking if you saw my message 🙂', 'Hello? Still interested?',
         'No worries if you are busy, let me know!']

# bad behaviour for reported conversations (kept mild on purpose)
BAD = {
    'Spam': ['Check out my channel for free crypto signals: promo.example.com', 'Follow my page and I will give you a free lesson!!',
             'Earn 5000 TL a week from home, message me for details', 'Use my referral code SKILL50 for a discount!!!'],
    'Scam attempt': ['Before we start, please send me 300 TL as a deposit.', 'I need your card details to book the room for our lesson.',
                     'Send me the code you received by SMS so I can verify your account.', 'Pay first, then we talk about lessons.'],
    'Harassment': ['Why are you ignoring me? Answer now.', 'I know you saw my message. Reply!', 'I will keep messaging until you answer.',
                   'Give me your phone number already.'],
    'Inappropriate language': ['This is a waste of my time, you clearly know nothing.', 'Stop being so useless and answer the question.',
                               'Your lessons are a joke.', 'Honestly, you are the worst teacher here.'],
    'No-show': ['Sorry, something came up again.', 'Cannot make it today either.', 'Oops, I forgot about our session.',
                'Let us reschedule, I am not coming today.'],
}
VICTIM = {
    'Spam': ['Please do not send me ads.', 'I am here to exchange skills, not for this.', 'I am reporting this.'],
    'Scam attempt': ['I will not send any money.', 'That is not how this platform works.', 'I am reporting this conversation.'],
    'Harassment': ['Please stop messaging me like this.', 'I am not comfortable with this.', 'I am going to report you.'],
    'Inappropriate language': ['There is no need to be rude.', 'Please be respectful.', 'I am ending this here and reporting it.'],
    'No-show': ['This is the third time you did not show up.', 'I waited for 40 minutes again.', 'I am reporting this, it is not fair.'],
}
REPORT_DETAILS = {
    'Spam': ['This user keeps sending advertisements instead of talking about the exchange.', 'Sent me promotional links several times.'],
    'Scam attempt': ['Asked me for money before any lesson.', 'Asked for my card details and an SMS code. Looks like a scam.'],
    'Harassment': ['Keeps sending aggressive messages even after I asked them to stop.', 'Pressured me to share my phone number.'],
    'Inappropriate language': ['Was insulting and rude in our chat.', 'Used disrespectful language during the conversation.'],
    'No-show': ['Did not show up to three planned sessions.', 'Repeatedly cancelled at the last minute and wasted my time.'],
    'Fake profile': ['The profile picture is taken from the internet and the skills look fake.', 'I think this account is not a real person.'],
    'Inappropriate profile content': ['The bio contains offensive content.', 'Profile picture is not appropriate.'],
    'Other': ['Something felt off about this user.', 'Please check this account.'],
}
PROFILE_REPORT_REASONS = ['Fake profile', 'Inappropriate profile content', 'Spam', 'Other']

REQUEST_NOTES = ['Saturdays work best for me.', 'Online sessions preferred.', 'Happy to start next week!', 'One hour per week?',
                 'Let us do 4 sessions each.', 'Flexible with timing.']

REVIEW_COMMENTS = {
    5: ['{name} is an amazing teacher, very patient and clear.', 'Learned so much {skill} in a few weeks. Highly recommend!',
        'Super friendly and well prepared every time.', 'Best exchange I have had here.', 'Explained {skill} better than my online course.',
        'Always on time and very motivating.'],
    4: ['Really good sessions, I learned a lot.', '{name} knows {skill} well. Sometimes a bit fast for me.',
        'Great experience overall, would do it again.', 'Helpful and kind, a few sessions got rescheduled.'],
    3: ['It was okay. Some sessions were useful.', 'Decent, but the lessons felt a bit unstructured.',
        'Nice person, but we did not cover much {skill}.'],
    2: ['Lessons were not well prepared.', 'Cancelled several times, hard to make progress.', 'Expected more, honestly.'],
    1: ['Did not really teach anything.', 'Very unreliable, would not recommend.', 'Missed most of our sessions.'],
}
