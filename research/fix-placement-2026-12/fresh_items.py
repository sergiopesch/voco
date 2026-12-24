"""New sentences, heard once after the rule was frozen and never used to tune it.

{typed|wanted} marks what was typed wrong. Synthetic text, longer than the first
study's, as dictations mostly are."""
G=dict(fmid="""
I spoke to the landlord this morning. He says the {boiler|broiler} in the kitchen will be repaired by Wednesday, so please leave the side gate open.
Thanks for the update. The {curtain|certain} parts we ordered have not arrived yet, but the supplier promised to call me back today.
We walked up the {hail|hill} behind the farm. The view was lovely and we could see all the way to the coast.
Could you print the {menus|minutes} from the last meeting? I want to read them on the train before I see Paul.
The new {tenant|tenants} moved in at the weekend. They seem friendly and they have two small dogs.
I {can|can't} make the call at three. Would it be possible to move it to Thursday morning instead?
Please book a {stable|table} for six people near the window, and tell them that one of us is allergic to nuts.
The {ruler|rule} is simple: whoever cooks does not have to wash the dishes afterwards.
My {ant|aunt} is visiting from Canada next week, so the spare room needs clean sheets and towels.
The {fright|freight} train was delayed for an hour because of snow on the line near the tunnel.
She wrote a {pome|poem} about the lighthouse and read it aloud at the end of the evening.
We need to {past|paste} the labels on the boxes before the van arrives this afternoon.
He keeps his {tolls|tools} in the shed at the back, next to the old lawn mower.
There is a small {leek|leak} under the sink. Put a bucket there until the plumber comes.
The {major|mayor} opened the new library yesterday, and more than two hundred people came along.
I found your {classes|glasses} on the sofa. I will bring them to the office tomorrow.
The {seen|scene} at the harbour was beautiful, with all the boats coming home at sunset.
Take the second {write|right} after the petrol station and park in front of the blue house.
The {wether|weather} forecast says it will rain all day, so let us eat indoors.
Remember to water the {tomorrow|tomatoes} while I am away and feed the cat twice a day.
""".strip().splitlines(),ffirst="""
{Fire|Five} of the chairs are broken. We should order some more before the concert.
{Then|Ten} minutes is not enough time to explain all of this to the new team.
{Dead|Dad} is picking us up from the airport at seven, so there is no need for a taxi.
{Lease|Please} remind everyone that the car park will be closed on Monday.
""".strip().splitlines(),flast="""
The recipe needs two eggs, a little butter and a spoon of {flower|flour}.
After the walk we all sat down by the {liar|fire}.
I have asked the shop to send us another {bucks|box}.
My favourite part of the holiday was the {beech|beach}.
""".strip().splitlines(),ftwo="""
The {bored|board} will {meat|meet} again on the first of June to discuss the budget.
Put the {bred|bread} in the oven and the {batter|butter} on the table, please.
""".strip().splitlines(),finsert="""
The shop is {|not} open on Sundays, so we should go there tomorrow.
I have {|already} paid the bill for the hotel and the car.
""".strip().splitlines(),fnumber="""
The meeting starts at {eight|three} and should finish before lunch.
We need {thirty|forty} copies of the report for the conference.
""".strip().splitlines(),fname="""
Can you ask {Carol|Karen} whether she still wants the old desk?
The parcel from {Marian|Miriam} was left with the neighbours yesterday.
We are meeting {Alan|Helen} outside the station at half past six.
""".strip().splitlines())
