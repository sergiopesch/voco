"""Sentences the rule was tuned on, and the ways each fix is said. Synthetic text."""
# {wrong|right}; one or more places. Synthetic everyday dictations.
MID="""
Meet me at the {beach|pier} on Friday if the weather holds.
Could you {affect|effect} the change before the meeting starts?
I left the {keys|cheese} on the kitchen table this morning.
We should {higher|hire} another designer before the summer.
Please send the {draft|graph} to Martin and copy the whole team.
The {plain|plane} lands at noon so I will be late for lunch.
She bought a new {coat|boat} for the trip to Scotland.
Let's move the {meeting|meaning} of the word to the first page.
He said the {patients|patience} of the staff was remarkable.
The {sales|sails} on the little ship were torn by the wind.
I think the {weather|leather} on that chair needs cleaning.
Can you check the {bear|beer} order for the party tonight?
They moved the {piano|panel} to the left side of the screen.
We need more {flower|flour} for the bread and the cakes.
The {write|right} side of the building faces the river.
My sister works in the {marketing|market in} town every Saturday.
The report covers the {fiscal|physical} security of the office.
Please add the {serial|cereal} to the shopping list for tomorrow.
I would like to {accept|except} the last item from the order.
The train was {late|light} blue with a white stripe.
Our new {clerk|clock} is hanging above the front door.
We walked along the {coast|coach} park until the bus came.
Turn the {hit|heat} down before you leave the house tonight.
The {whole|hole} in the fence lets the dog into the garden.
I put the {letter|ladder} against the wall behind the garage.
You can {fine|find} the address at the bottom of the page.
There is a {ship|sheep} in the field next to our house.
The doctor told me to {rest|test} the machine twice a day.
Put the {glasses|classes} on the timetable for next term.
We are going to {paint|print} the photos on thick paper.
""".strip().splitlines()
FIRST="""
{Mail|Kale} soup is on the menu for lunch today.
{Peer|Pier} seven is closed until the end of March.
{Wear|Where} did you put the blue folder yesterday?
{Hour|Our} neighbours are coming over for dinner on Sunday.
{Tales|Sales} went up by a third in the last quarter.
{Marked|Mark} is bringing the drinks and the paper plates.
{Boats|Votes} are counted on the first Monday of the month.
{Peas|Please} let me know when the parcel arrives.
""".strip().splitlines()
LAST="""
I will bring the drinks and you can bring the {cakes|kites}.
The children are playing outside in the {son|sun}.
We spent the whole afternoon walking on the {beach|pier}.
He parked the car right behind the {bank|van}.
She asked me to water the {plants|pants}.
Before you go to bed, remember to feed the {coat|goat}.
Our holiday starts on the last day of {mine|May}.
Please remember to lock the front {store|door}.
""".strip().splitlines()
TWO="""
The {plain|plane} leaves at {nice|nine} so we need a taxi early.
I bought {bred|bread} and {male|milk} from the shop on the corner.
Send the {boys|invoice} to {Marking|Martin} before the end of the week.
We will {meat|meet} at the {beach|pier} on Friday evening.
The {read|red} car is parked behind the {hole|hall} near the church.
Ask the {guest|guests} to {right|write} their names in the book.
""".strip().splitlines()
INSERT="""
We are meeting at the {|old} pier on Thursday afternoon.
I do {|not} think the shop is open on Sunday.
Please send the {|final} report to the whole team today.
She has worked {|here} for ten years as a teacher.
The blue car {|is} parked behind the church hall.
""".strip().splitlines()
DELETE="""
We are meeting at the {the|} pier on Thursday afternoon.
Please send the {old|} report to the whole team today.
I really {really|} like the colour of the kitchen.
You should {not|} call the office before lunch time.
The blue car is {a|} parked behind the church hall.
""".strip().splitlines()
NUMBER="""
The train leaves platform {fifty|fifteen} at noon on Monday.
We ordered {sixty|sixteen} chairs for the big room upstairs.
Dinner is at {nine|five} o'clock in the small restaurant.
There were {two|ten} people waiting outside the shop.
The rent goes up by {forty|fourteen} pounds next month.
""".strip().splitlines()
NAME="""
I spoke to {Katherine|Kathleen} about the plans for the garden.
Please forward this to {Marcus|Margaret} before the end of the day.
The office in {Austin|Boston} will be closed all next week.
We had lunch with {Shivan|Siobhan} and her brother on Tuesday.
Ask {Neil|Niamh} if she can come to the cinema with us.
My cousin moved to {Leads|Leeds} after he finished school.
""".strip().splitlines()
import re
G=dict(mid=MID,first=FIRST,last=LAST,two=TWO,insert=INSERT,delete=DELETE,number=NUMBER,name=NAME)
P=re.compile(r'\{([^|}]*)\|([^}]*)\}')
def sq(s): return re.sub(r' +',' ',s).strip().replace(' .','.')
def items():
    for kind,rows in G.items():
        for n,row in enumerate(rows):
            m=list(P.finditer(row)); L=row[:m[0].start()].split(); R=row[m[-1].end():].split()
            R=[w for w in R if re.search(r'\w',w)]
            core=sq(P.sub(r'\2',row[m[0].start():m[-1].end()])); bad=sq(P.sub(r'\1',row[m[0].start():m[-1].end()]))
            yield dict(id=f'{kind}{n}',kind=kind,typed=sq(P.sub(r'\1',row)),wanted=sq(P.sub(r'\2',row)),L=L,R=R,right=core,wrong=bad)
def styles(i):
    L,R,r,w=i['L'],i['R'],i['right'],i['wrong']; j=lambda *x:' '.join(x).replace('  ',' ').strip().rstrip('.?!,')
    n=lambda k:j(*L[-k:],r,*R[:k])
    s=dict(n1=n(1),n2=n(2),n3=n(3),sentence=i['wanted'],before=j(*L[-3:],r),after=j(r,*R[:3]),
      no_n2='No, '+n(2),um_n2='Um, '+n(2),sorry_n2='Sorry, '+n(2),meant_n2='I meant '+n(2),said_n2='I said '+n(2),should_n2='It should be '+n(2),
      change_n2='Change it to '+n(2), mid_um=j(*L[-2:],'um,',r,*R[:2]))
    if r:
        s.update(word=r,no_word='No, '+r,meant_word='I meant '+r,said_word='I said '+r,should_word='It should be '+r)
        if w and i['kind']!='two':
            s.update({'not':f'{r}, not {w}','notrev':f'Not {w}, {r}','change':f'Change {w} to {r}','replace':f'Replace {w} with {r}'})
            sp=' '.join(', '.join(c for c in x.upper()) for x in r.split())
            s.update(spell=sp,its_spell="It's "+sp,word_spell=f'{r}. {sp}')
    return s
if __name__=='__main__':
    I=list(items()); print(len(I)); print(I[0],styles(I[0])); print(sum(len(styles(i)) for i in I)); print(I[-2]); 
