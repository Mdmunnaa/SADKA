import datetime

from django.core.cache import cache
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from blog.models import BlogPost


class BlogTests(TestCase):
    def setUp(self):
        cache.clear()

    def test_scheduled_post_appears_after_its_time(self):
        past = BlogPost.objects.create(title='আগের পোস্ট', excerpt='e', content='<p>x</p>', status='scheduled',
                                       published_at=timezone.now() - datetime.timedelta(hours=1))
        future = BlogPost.objects.create(title='পরের পোস্ট', excerpt='e', content='<p>x</p>', status='scheduled',
                                         published_at=timezone.now() + datetime.timedelta(days=1))
        draft = BlogPost.objects.create(title='খসড়া', excerpt='e', content='<p>x</p>', status='draft')
        visible = set(BlogPost.published.values_list('pk', flat=True))
        self.assertEqual(visible, {past.pk})
        self.assertEqual(self.client.get(reverse('blog_detail', args=[past.slug])).status_code, 200)
        self.assertEqual(self.client.get(reverse('blog_detail', args=[future.slug])).status_code, 404)
        self.assertEqual(self.client.get(reverse('blog_detail', args=[draft.slug])).status_code, 404)

    def test_dangerous_html_removed(self):
        post = BlogPost.objects.create(
            title='t', excerpt='e', status='published',
            content='<p onclick="steal()">ভালো<script>alert(1)</script></p>'
                    '<a href="javascript:alert(1)">x</a><img src="/media/a.jpg" onerror="x()">'
                    '<figure class="image"><img src="/media/b.jpg" alt="b"></figure>',
        )
        self.assertNotIn('script', post.content)
        self.assertNotIn('onclick', post.content)
        self.assertNotIn('javascript:', post.content)
        self.assertNotIn('onerror', post.content)
        self.assertIn('<figure class="image">', post.content)
        self.assertIn('ভালো', post.content)
