import React, { useState, useEffect, useRef } from 'react';
import emailjs from '@emailjs/browser';
import {
  BufferAttribute,
  BufferGeometry,
  Group,
  Mesh,
  MeshBasicMaterial,
  PerspectiveCamera,
  Points,
  PointsMaterial,
  Scene,
  TorusGeometry,
  TorusKnotGeometry,
  WebGLRenderer
} from 'three';
import {
  FaGithub,
  FaLinkedin,
  FaFacebook,
  FaInstagram,
  FaTelegram,
  FaWhatsapp,
  FaEnvelope
} from 'react-icons/fa';
import { FaXTwitter } from 'react-icons/fa6';
import profileImage from './assets/derrick.jpeg';
import './App.css';
import PortfolioChatWidget from './components/PortfolioChatWidget.jsx';

function BackgroundScene({ theme }) {
  const mountRef = useRef(null);

  useEffect(() => {
    const mount = mountRef.current;
    if (!mount) return undefined;

    const scene = new Scene();
    const camera = new PerspectiveCamera(42, 1, 0.1, 100);
    camera.position.z = 7;

    const renderer = new WebGLRenderer({ alpha: true, antialias: true });
    renderer.setPixelRatio(Math.min(window.devicePixelRatio, 1.5));
    renderer.setSize(window.innerWidth, window.innerHeight);
    mount.appendChild(renderer.domElement);

    const orbitGroup = new Group();
    orbitGroup.position.set(2.25, 0.15, -0.5);
    scene.add(orbitGroup);

    const knot = new Mesh(
      new TorusKnotGeometry(1.35, 0.012, 180, 8, 2, 3),
      new MeshBasicMaterial({ transparent: true, opacity: theme === 'dark' ? 0.28 : 0.2 })
    );
    orbitGroup.add(knot);

    const latitudeRing = new Mesh(
      new TorusGeometry(1.9, 0.006, 6, 120),
      new MeshBasicMaterial({ transparent: true, opacity: theme === 'dark' ? 0.16 : 0.13 })
    );
    latitudeRing.rotation.set(0.95, 0.45, 0.2);
    orbitGroup.add(latitudeRing);

    const orbitRing = new Mesh(
      new TorusGeometry(1.65, 0.008, 6, 120),
      new MeshBasicMaterial({ transparent: true, opacity: theme === 'dark' ? 0.2 : 0.16 })
    );
    orbitRing.rotation.set(0.3, 1.05, 0.6);
    orbitGroup.add(orbitRing);

    const particlePositions = new Float32Array(180 * 3);
    for (let index = 0; index < particlePositions.length; index += 3) {
      particlePositions[index] = (Math.random() - 0.5) * 11;
      particlePositions[index + 1] = (Math.random() - 0.5) * 7;
      particlePositions[index + 2] = (Math.random() - 0.5) * 4 - 1;
    }
    const particleGeometry = new BufferGeometry();
    particleGeometry.setAttribute('position', new BufferAttribute(particlePositions, 3));
    const particles = new Points(
      particleGeometry,
      new PointsMaterial({ size: 0.018, transparent: true, opacity: theme === 'dark' ? 0.48 : 0.35 })
    );
    scene.add(particles);

    const accentColor = theme === 'dark' ? '#38bdf8' : '#0284c7';
    orbitGroup.children.forEach((mesh) => mesh.material.color.set(accentColor));
    particles.material.color.set(theme === 'dark' ? '#94dfff' : '#2583a9');

    const resize = () => {
      camera.aspect = window.innerWidth / window.innerHeight;
      camera.position.x = window.innerWidth < 700 ? 0.9 : 0;
      camera.updateProjectionMatrix();
      renderer.setSize(window.innerWidth, window.innerHeight);
    };
    resize();

    const motionPreference = window.matchMedia('(prefers-reduced-motion: reduce)');
    let frameId;
    const render = () => {
      if (!motionPreference.matches) {
        orbitGroup.rotation.y += 0.0015;
        orbitGroup.rotation.x = Math.sin(performance.now() * 0.0002) * 0.08;
      }
      renderer.render(scene, camera);
      if (!motionPreference.matches) frameId = window.requestAnimationFrame(render);
    };
    render();

    window.addEventListener('resize', resize);
    return () => {
      window.cancelAnimationFrame(frameId);
      window.removeEventListener('resize', resize);
      particleGeometry.dispose();
      orbitGroup.traverse((object) => {
        object.geometry?.dispose();
        object.material?.dispose();
      });
      particles.material.dispose();
      renderer.dispose();
      mount.removeChild(renderer.domElement);
    };
  }, [theme]);

  return <div className="background-scene" ref={mountRef} aria-hidden="true" />;
}

const navItems = [
  { id: 'home', label: 'Home' },
  { id: 'projects', label: 'Projects' },
  { id: 'skills', label: 'Skills' },
  { id: 'about', label: 'About' },
  { id: 'contact', label: 'Contact' }
];

const socialGroups = [
  {
    label: 'Professional',
    links: [
      {
        label: 'GitHub',
        href: 'https://github.com/Dickens12-derrick',
        icon: <FaGithub aria-hidden="true" />
      },
      {
        label: 'LinkedIn',
        href: 'https://www.linkedin.com/in/derrick-dickens-omoding-19278840b',
        icon: <FaLinkedin aria-hidden="true" />
      },
      {
        label: 'Email',
        href: 'mailto:ddickensomoding@gmail.com?subject=Portfolio%20Inquiry',
        icon: <FaEnvelope aria-hidden="true" />
      },
      {
        label: 'WhatsApp',
        href: 'https://wa.me/256742258343',
        icon: <FaWhatsapp aria-hidden="true" />
      }
    ]
  },
  {
    label: 'Social',
    links: [
      {
        label: 'X',
        href: 'https://x.com/Omoding45968',
        icon: <FaXTwitter aria-hidden="true" />
      },
      {
        label: 'Instagram',
        href: 'https://www.instagram.com/omodingderrick/',
        icon: <FaInstagram aria-hidden="true" />
      },
      {
        label: 'Telegram',
        href: 'https://t.me/dd_omoding',
        icon: <FaTelegram aria-hidden="true" />
      },
      {
        label: 'Facebook',
        href: 'https://www.facebook.com/da.dext.ding',
        icon: <FaFacebook aria-hidden="true" />
      }
    ]
  }
];

export default function App() {
  const [theme, setTheme] = useState(() => localStorage.getItem('theme') || 'dark');
  const [isSending, setIsSending] = useState(false);
  const [sendStatus, setSendStatus] = useState(null);
  const [menuOpen, setMenuOpen] = useState(false);
  const [activeSection, setActiveSection] = useState('home');
  const form = useRef();

  useEffect(() => {
    fetch('https://dickens-portfolio.onrender.com/api/health').catch(() => undefined);
  }, []);

  useEffect(() => {
    document.documentElement.setAttribute('data-theme', theme);
    localStorage.setItem('theme', theme);
  }, [theme]);

  useEffect(() => {
    const sections = navItems
      .map((item) => document.getElementById(item.id))
      .filter(Boolean);
    const observer = new IntersectionObserver(
      (entries) => {
        const visible = entries
          .filter((entry) => entry.isIntersecting)
          .sort((a, b) => b.intersectionRatio - a.intersectionRatio)[0];
        if (visible?.target?.id) setActiveSection(visible.target.id);
      },
      { rootMargin: '-45% 0px -45% 0px', threshold: [0.1, 0.25, 0.5] }
    );
    sections.forEach((section) => observer.observe(section));
    return () => observer.disconnect();
  }, []);

  useEffect(() => {
    if (!menuOpen) return undefined;
    const closeOnEscape = (event) => {
      if (event.key === 'Escape') setMenuOpen(false);
    };
    window.addEventListener('keydown', closeOnEscape);
    return () => window.removeEventListener('keydown', closeOnEscape);
  }, [menuOpen]);

  const toggleTheme = () => {
    setTheme((prevTheme) => (prevTheme === 'dark' ? 'light' : 'dark'));
  };

  const sendEmail = async (e) => {
    e.preventDefault();

    setSendStatus(null);
    const serviceId = import.meta.env.VITE_EMAILJS_SERVICE_ID;
    const templateId = import.meta.env.VITE_EMAILJS_TEMPLATE_ID;
    const publicKey = import.meta.env.VITE_EMAILJS_PUBLIC_KEY;

    if (!serviceId || !templateId || !publicKey) {
      setSendStatus({
        type: 'error',
        message: 'EmailJS is not configured yet. Add VITE_EMAILJS_SERVICE_ID, VITE_EMAILJS_TEMPLATE_ID, and VITE_EMAILJS_PUBLIC_KEY to your .env file, then restart the app.'
      });
      return;
    }

    const formData = new FormData(form.current);
    const userName = String(formData.get('user_name') || '').trim();
    const userEmail = String(formData.get('user_email') || '').trim();
    const message = String(formData.get('message') || '').trim();

    if (!userName || !userEmail || !message) {
      setSendStatus({
        type: 'error',
        message: 'Please enter your name, a valid email address, and a message.'
      });
      return;
    }

    setIsSending(true);
    const templateParams = {
      from_name: userName,
      user_name: userName,
      user_email: userEmail,
      message,
      reply_to: userEmail,
      title: 'Portfolio contact form',
    };

    try {
      await emailjs.send(serviceId, templateId, templateParams, { publicKey });
      setSendStatus({ type: 'success', message: 'Thanks for reaching out. Your message has been sent.' });
      form.current?.reset();
    } catch (error) {
      console.error('EmailJS send failed:', error);
      const errorDetail = typeof error?.text === 'string'
        ? error.text
        : error instanceof Error
          ? error.message
          : '';
      setSendStatus({
        type: 'error',
        message: errorDetail
          ? `Your message could not be sent: ${errorDetail}. Please try again or email me directly.`
          : 'Your message could not be sent. Please try again or email me directly.'
      });
    } finally {
      setIsSending(false);
    }
  };

 const skills = [
  {
    category: 'Frontend',
    items: ['React', 'Next.js', 'JavaScript', 'TypeScript', 'Tailwind CSS', 'PWA (Progressive Web Apps)', 'HTML5 & CSS3']
  },
  {
    category: 'Mobile & Apps',
    items: ['React Native', 'Expo', 'MVVM Architecture', 'Responsive UI', 'Mobile UX', 'Java', 'Kotlin']
  },
  {
    category: 'Backend & Database',
    items: ['Node.js', 'Express.js', 'CRUD Operations', 'REST & GraphQL APIs', 'PostgreSQL', 'MongoDB', 'Firebase', 'MariaDB/MySQL', 'phpMyAdmin']
  },
  {
    category: 'DevOps & Cloud',
    items: ['Docker', 'AWS (S3/EC2)', 'Vercel / Netlify', 'CI/CD (GitHub Actions)', 'Linux', 'Render']
  },
  {
    category: 'Testing & Tools',
    items: ['Jest', 'Cypress / Playwright', 'Git & GitHub', 'Figma', 'Postman']
  }
];


  const projects = [
    {
      title: 'Personal Portfolio',
      description: 'A polished one-page portfolio that highlights projects, experience, and ways to connect.',
      tags: ['React', 'CSS', 'Responsive'],
      github: 'https://github.com/Dickens12-derrick/Dickens_Portfolio.git',
      demo: '#'
    },
    {
      title: 'E Katale ConsumerApp',
      description: 'An interactive shopping experience with product browsing, filtering, and cart-friendly interactions.',
      tags: ['React Native', 'TypeScript', 'Expo'],
      featured: true,
      github: 'https://github.com/Dickens12-derrick/Dickens-CosumerApp.git',
      demo: '#'
    },
    {
      title: 'E Katale Landing Page',
      description: 'A clean landing page for showcasing product categories, services, and partner offerings.',
      tags: ['React', 'Tailwind CSS', 'UI Design'],
      github: 'https://github.com/Dickens12-derrick/E-Katale-Landing-Page.git',
      demo: '#'
    },
    {
      title: 'ShambaLink Website',
      description: 'A modern website for the ShambaLink platform, designed to provide an excellent user experience for farmers and buyers.',
      tags: ['HTML', 'CSS', 'JavaScript', 'Responsive Design'],
      featured: true,
      github: 'https://github.com/Dickens12-derrick/ShambaLink-Website.git',
      demo: '#'
    },
    {
      title: 'Abim MarketLink Mobile Application',
      description: 'An application built for linking farmers to trusted buyers. I built this app for my Project Course Work.',
      tags: ['Kotlin', 'Android Studio', 'Mobile Development'],
      github: 'https://github.com/Dickens12-derrick/Abim-MarketLink-Mobile-Application.git',
      demo: '#'
    },
    {
      title: 'UniShare-Uganda',
      description: 'A platform for sharing educational resources and connecting students and educators.',
      tags: ['HTML', 'CSS', 'JavaScript', 'Responsive Design'],
      github: 'https://github.com/Dickens12-derrick/unishare.git',
      demo: '#'
    },
    {
      title: 'Uni-Share Nkumba University Application',
      description: 'A mobile application for students to share notes, resources, and collaborate on academic projects.',
      tags: ['Kotlin', 'Firebase', 'Mobile Development'],
      github: 'https://github.com/Dickens12-derrick/UNI-SHARE-NU-APP.git',
      demo: '#'
    },
    {
      title: 'Daily Planner App',
      description: 'A simple yet effective daily planner application timetable to help users organize their tasks and manage their time. it allows users to create, edit, and delete tasks, set reminders, and track progress.',
      tags: ['React', 'JavaScript', 'Tailwind CSS', 'State Management'],
      github: 'https://github.com/Dickens12-derrick/Daily-Planner-App.git',
      demo: '#'
    },
    {
      title: 'RIMA East Africa Management System',
      description: 'A comprehensive management system for tracking and managing operations in the RIMA East Africa Limited.',
      tags: ['PHP', 'MariaDB/MySQL', 'LAMP', 'phpmyadmin'],
      github: 'https://github.com/Dickens12-derrick/Rima-East-Africa-Management-System.git',
      demo: '#'
    },
    {
      title: 'Busiime Seed Sec Sch Website',
      description: 'A website for Busiime Seed Secondary School that provides information about the school, its programs, and its community.',
      tags: ['HTML', 'CSS', 'JavaScript'],
      github: 'https://github.com/Dickens12-derrick/Busiime-Seed-Sec-Sch.git',
      demo: '#'
    }
  ];

  const featuredProjects = projects.filter((project) => project.featured);
  const otherProjects = projects.filter((project) => !project.featured);

  const renderProject = (project) => {
    const hasDemo = project.demo && project.demo !== '#';
    return (
      <article key={project.title} className={project.featured ? 'project-card featured' : 'project-card'}>
        <div>
          <h3 className="project-title">{project.title}</h3>
          <p className="project-desc">{project.description}</p>
          <div className="project-tags">
            {project.tags.map((tag) => (
              <span key={tag} className="tag">{tag}</span>
            ))}
          </div>
        </div>
        <div className="project-links">
          <a href={project.github} target="_blank" rel="noreferrer">Source Code</a>
          {hasDemo && <a href={project.demo} target="_blank" rel="noreferrer">Live Demo</a>}
        </div>
      </article>
    );
  };

  return (
    <div className="app">
      <a className="skip-link" href="#content">Skip to content</a>
      <BackgroundScene theme={theme} />
      <header className={menuOpen ? 'navbar menu-open' : 'navbar'}>
        <div className="container nav-container">
          <a
            href="#home"
            className="brand"
            aria-label="Derrick Dickens Omoding, home"
            onClick={() => setMenuOpen(false)}
          >
            <span className="brand-mark" aria-hidden="true">
              <img src={profileImage} alt="" />
              <span>DDO</span>
            </span>
            <span className="brand-copy">
              <strong>Derrick Dickens Omoding</strong>
              <small>Information Systems and Technology Student · Nkumba University</small>
            </span>
          </a>
          <div className="nav-controls">
            <nav aria-label="Main navigation">
              <ul id="site-nav" className="nav-links">
                {navItems.map((item) => (
                  <li key={item.id}>
                    <a
                      href={`#${item.id}`}
                      className={activeSection === item.id ? 'active' : undefined}
                      aria-current={activeSection === item.id ? 'location' : undefined}
                      onClick={() => setMenuOpen(false)}
                    >
                      {item.label}
                    </a>
                  </li>
                ))}
              </ul>
            </nav>
            <button className="theme-toggle" onClick={toggleTheme} aria-label="Toggle theme">
              {theme === 'dark' ? '☀️' : '🌙'}
            </button>
            <button
              className="menu-toggle"
              type="button"
              aria-expanded={menuOpen}
              aria-controls="site-nav"
              aria-label={menuOpen ? 'Close menu' : 'Open menu'}
              onClick={() => setMenuOpen((open) => !open)}
            >
              <span />
              <span />
              <span />
            </button>
          </div>
        </div>
      </header>

      <main id="content" className="container">
        <section id="home" className="hero">
          <div className="hero-content">
            <p className="eyebrow">Information Systems and Technology Student · Web &amp; Mobile Development</p>
            <h1 className="hero-title">
              Hello, I'm <span className="highlight">Derrick Dickens Omoding</span>
            </h1>
            <p className="hero-copy">
              I'm a student at Nkumba University building practical skills in computer systems, web development, and digital problem solving. I enjoy turning ideas into usable solutions through thoughtful design and reliable implementation.
            </p>
            <div className="hero-ctas">
              <a href="#projects" className="btn btn-primary">View Projects</a>
              <a href="#contact" className="btn btn-secondary">Contact Me</a>
            </div>

            <div className="social-groups" aria-label="Social and professional links">
              {socialGroups.map((group) => (
                <div className="social-group" key={group.label}>
                  <span className="social-group-label">{group.label}</span>
                  <ul className="social-links">
                    {group.links.map((link) => (
                      <li key={link.label}>
                        <a
                          href={link.href}
                          aria-label={link.label}
                          title={link.label}
                          target={link.href.startsWith('http') ? '_blank' : undefined}
                          rel={link.href.startsWith('http') ? 'noopener noreferrer' : undefined}
                        >
                          {link.icon}
                          <span>{link.label}</span>
                        </a>
                      </li>
                    ))}
                  </ul>
                </div>
              ))}
            </div>
          </div>

          <div className="hero-avatar">
            <div className="portrait-frame">
              <img src={profileImage} alt="Derrick Dickens Omoding" />
              <div className="portrait-caption">
                <span>Derrick Dickens Omoding - Nkumba University</span>
                <strong>Information Systems and Technology Student</strong>
              </div>
            </div>
          </div>
        </section>

        <section id="projects" className="section">
          <div className="section-heading">
            <p className="eyebrow">Projects / Work</p>
            <h2 className="section-title">Selected work</h2>
            <p className="section-description">
              I enjoy translating ideas into practical digital experiences that are useful, polished, and easy to navigate.
            </p>
          </div>
          <div className="projects-featured">
            {featuredProjects.map(renderProject)}
          </div>
          <div className="projects-grid">
            {otherProjects.map(renderProject)}
          </div>
        </section>

        <section id="skills" className="section">
          <div className="section-heading">
            <p className="eyebrow">Skills</p>
            <h2 className="section-title">What I work with</h2>
          </div>
          <div className="skills-grid">
            {skills.map((skillGroup) => (
              <div key={skillGroup.category} className="skill-card">
                <h3>{skillGroup.category}</h3>
                <ul className="skill-chips">
                  {skillGroup.items.map((item) => (
                    <li key={item}>{item}</li>
                  ))}
                </ul>
              </div>
            ))}
          </div>
        </section>

        <section id="about" className="section">
          <div className="section-heading">
            <p className="eyebrow">About</p>
            <h2 className="section-title">A little more about me</h2>
          </div>
          <div className="about-grid">
            <div className="about-card">
              <p>
                I am an aspiring Information Systems and Technology professional who enjoys learning by building. My focus is on creating dependable digital experiences, improving my technical foundation, and growing into a confident developer.
              </p>
              <p>
                Beyond the screen, I value teamwork, curiosity, and continuous improvement. I am especially interested in web and mobile development because it lets me turn ideas into tools that people can actually use.
              </p>
            </div>
            <div className="about-card">
              <h3>What I bring</h3>
              <ul className="about-list">
                <li>Strong interest in user-friendly design</li>
                <li>Willingness to learn quickly and adapt</li>
                <li>Focus on clean structure and practical delivery</li>
                <li>Comfort working with modern web tools</li>
              </ul>
            </div>
          </div>
        </section>

        <section id="contact" className="section">
          <div className="section-heading">
            <p className="eyebrow">Contact</p>
            <h2 className="section-title">Let's connect</h2>
            <p className="section-description">
              I'm open to collaborations, internships, and conversations about building something meaningful.
            </p>
          </div>
          <div className="contact-container">
            <div className="contact-info">
              <p className="contact-lead">Have a project, opportunity, or idea in mind?</p>
              <p>Send me a message or use one of the direct contact options below.</p>
              <p>
                <strong>Email:</strong>{' '}
                <a className="contact-link" href="mailto:ddickensomoding@gmail.com?subject=Portfolio%20Inquiry" data-hover="Send email" aria-label="Send an email to Derrick Dickens Omoding">
                  ddickensomoding@gmail.com
                </a>
              </p>
              <p>
                <strong>Phone:</strong>{' '}
                <a className="contact-link" href="tel:+256742258343" data-hover="Call Now" aria-label="Call Derrick Dickens Omoding">
                  +256 742 258 343
                </a>
              </p>
              <p><strong>Location:</strong> Uganda • Open to remote and collaborative work</p>
              <div className="contact-social-links" aria-label="More ways to connect">
                <a href="https://wa.me/256742258343" target="_blank" rel="noopener noreferrer" aria-label="Message Derrick on WhatsApp">
                  <FaWhatsapp aria-hidden="true" />
                  <span>WhatsApp</span>
                </a>
                <a href="https://www.linkedin.com/in/derrick-dickens-omoding-19278840b" target="_blank" rel="noopener noreferrer" aria-label="Connect with Derrick on LinkedIn">
                  <FaLinkedin aria-hidden="true" />
                  <span>LinkedIn</span>
                </a>
              </div>
            </div>

            <form ref={form} className="contact-form" onSubmit={sendEmail} aria-busy={isSending}>
              <div className="form-intro form-span">
                <h3>Send a message</h3>
                <p>I'll get back to you using the email address you provide.</p>
              </div>
              <div className="form-group">
                <label htmlFor="user_name">Name</label>
                <input
                  type="text"
                  id="user_name"
                  name="user_name"
                  autoComplete="name"
                  maxLength={100}
                  placeholder="Your name"
                  required
                  disabled={isSending}
                />
              </div>
              <div className="form-group">
                <label htmlFor="user_email">Email</label>
                <input
                  type="email"
                  id="user_email"
                  name="user_email"
                  autoComplete="email"
                  maxLength={254}
                  placeholder="you@gmail.com"
                  required
                  disabled={isSending}
                />
              </div>
              <div className="form-group form-span">
                <label htmlFor="message">Message</label>
                <textarea
                  id="message"
                  name="message"
                  rows="5"
                  maxLength={5000}
                  placeholder="Tell me a little about your project or opportunity..."
                  required
                  disabled={isSending}
                />
              </div>
              <div className="form-submit form-span">
                <button type="submit" className="btn btn-primary" disabled={isSending}>
                  {isSending ? 'Sending message…' : 'Send message'}
                </button>
                <span className="form-note">Powered by EmailJS. Please do not include sensitive information.</span>
              </div>
              {sendStatus && (
                <p className="form-status form-span" data-state={sendStatus.type} role="status">
                  {sendStatus.message}{' '}
                  {sendStatus.type === 'error' && (
                    <a href="mailto:ddickensomoding@gmail.com?subject=Portfolio%20Inquiry">Email me directly</a>
                  )}
                </p>
              )}
            </form>
          </div>
        </section>
      </main>

      <footer className="footer">
        <div className="container footer-content">
          <a className="footer-brand" href="#home">DDO</a>
          <p>© {new Date().getFullYear()} Derrick Dickens Omoding</p>
          <a href="#contact">Let's connect <span aria-hidden="true">↑</span></a>
        </div>
      </footer>
      <PortfolioChatWidget />
    </div>
  );
}