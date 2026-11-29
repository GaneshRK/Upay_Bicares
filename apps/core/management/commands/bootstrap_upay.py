from django.core.management.base import BaseCommand
from django.contrib.auth import get_user_model
from apps.core.models import LoanProduct
class Command(BaseCommand):
 help='Create demo users and a sample loan product for local evaluation.'
 def handle(self,*args,**kwargs):
  U=get_user_model()
  records=[('admin@upay.local','UpayAdmin!234','UPAY','Admin','ADMIN'),('collector@upay.local','Collector!234','Demo','Collector','COLLECTOR'),('customer@upay.local','Customer!234','Demo','Customer','CUSTOMER')]
  for email,pw,first,last,role in records:
   u,created=U.objects.get_or_create(username=email,defaults={'email':email,'first_name':first,'last_name':last,'role':role,'is_staff':role=='ADMIN','is_superuser':role=='ADMIN'})
   if created:u.set_password(pw);u.save()
   self.stdout.write(f'{role}: {email} / {pw} ({u.public_id or "admin"})')
  LoanProduct.objects.get_or_create(name='Standard Weekly Support',defaults={'description':'Sample product for local testing only.','min_amount':1000,'max_amount':100000,'annual_rate':12,'frequency':'WEEKLY','min_duration':4,'max_duration':52})
  self.stdout.write(self.style.SUCCESS('Bootstrap complete.'))
